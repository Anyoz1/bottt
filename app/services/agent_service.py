from decimal import Decimal
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.db.models import (
    AgentConversation,
    AgentMessage,
    AppUser,
    MvpAcceptance,
    MvpDiscrepancy,
    MvpDiscrepancyAct,
    MvpInvoice,
    Order,
    Organization,
)


async def answer_agent_question(session: AsyncSession, question: str, user_context: dict | None = None) -> str:
    q = question.lower().strip()
    user_id = _uuid_or_none((user_context or {}).get("app_user_id"))
    conversation = await _conversation(session, user_id)
    session.add(AgentMessage(conversation_id=conversation.id, role="user", content=question))

    if "что есть в базе" in q or "свод" in q:
        stores = await session.scalar(select(func.count(Organization.id)).where(Organization.org_type == "store"))
        suppliers = await session.scalar(select(func.count(Organization.id)).where(Organization.org_type == "distributor"))
        invoices = await session.scalar(select(func.count(MvpInvoice.id)))
        acts = await session.scalar(select(func.count(MvpDiscrepancyAct.id)))
        discrepancies = await session.scalar(select(func.count(MvpDiscrepancy.id)))
        answer = (
            "📊 В базе:\n"
            f"🏪 Магазины: {stores or 0}\n"
            f"🚚 Поставщики: {suppliers or 0}\n"
            f"📦 Накладные: {invoices or 0}\n"
            f"⚠️ Акты: {acts or 0}\n"
            f"🔧 Расхождения: {discrepancies or 0}"
        )
    elif "наклад" in q and "магаз" in q or "мои наклад" in q:
        answer = await _store_invoices_answer(session, user_context)
    elif "акты" in q and "постав" in q or "входящие акты" in q:
        answer = await _supplier_acts_answer(session, user_context)
    elif "сколько расхожд" in q or "расхожд" in q:
        count = await session.scalar(select(func.count(MvpDiscrepancy.id)))
        answer = f"⚠️ Расхождений в базе: {count or 0}"
    elif "как принять" in q:
        answer = "✅ Как принять накладную: откройте 📦 Мои накладные → выберите накладную → начните приёмку → проверьте товары → сформируйте акт или примите без расхождений."
    elif "брак" in q:
        answer = "🧱 Как зафиксировать брак: в приёмке выберите товар → 🧱 Брак → введите количество → прикрепите фото или нажмите «Пропустить для демо» → добавьте комментарий."
    elif "фото" in q or "найти товар" in q:
        answer = "📸 Поиск товара: в карточке товара нажмите «Найти товар по фото/числу», отправьте фото или введите 1/2/3, штрихкод или название."
    elif "сумма после коррект" in q or "итог" in q:
        answer = await _corrected_sum_answer(session)
    elif "недостач" in q:
        answer = "➖ Недостача: выберите товар → «Недостача» → введите фактическое количество. Бот посчитает отрицательную корректировку суммы."
    else:
        answer = _fallback()

    session.add(AgentMessage(conversation_id=conversation.id, role="assistant", content=answer))
    await session.commit()
    return answer


async def answer_question(session: AsyncSession, text: str) -> str:
    return await answer_agent_question(session, text)


async def _conversation(session: AsyncSession, user_id: UUID | None) -> AgentConversation:
    conversation = await session.scalar(
        select(AgentConversation).where(AgentConversation.user_id == user_id).order_by(AgentConversation.created_at.desc())
    )
    if conversation:
        return conversation
    conversation = AgentConversation(user_id=user_id, title="Telegram agent")
    session.add(conversation)
    await session.flush()
    return conversation


async def _store_invoices_answer(session: AsyncSession, user_context: dict | None) -> str:
    store_id = _uuid_or_none((user_context or {}).get("store_org_id"))
    stmt = select(MvpInvoice).join(Order).options(selectinload(MvpInvoice.items), selectinload(MvpInvoice.order))
    if store_id:
        stmt = stmt.where(Order.store_org_id == store_id)
    invoices = list(await session.scalars(stmt.order_by(MvpInvoice.created_at.desc()).limit(10)))
    if not invoices:
        return "Пока накладных нет. Нажмите /demo."
    return "📦 Накладные магазина:\n" + "\n".join(
        f"• {i.invoice_number}: {i.order.status}, {money(i.total_sum)} ₸, позиций {len(i.items)}" for i in invoices
    )


async def _supplier_acts_answer(session: AsyncSession, user_context: dict | None) -> str:
    supplier_id = _uuid_or_none((user_context or {}).get("supplier_org_id"))
    stmt = (
        select(MvpDiscrepancyAct)
        .join(MvpAcceptance, MvpDiscrepancyAct.acceptance_id == MvpAcceptance.id)
        .join(Order, MvpAcceptance.order_id == Order.id)
        .options(selectinload(MvpDiscrepancyAct.acceptance))
        .order_by(MvpDiscrepancyAct.created_at.desc())
        .limit(10)
    )
    if supplier_id:
        stmt = stmt.where(Order.supplier_org_id == supplier_id)
    acts = list(await session.scalars(stmt))
    if not acts:
        return "Пока актов у поставщика нет."
    return "⚠️ Акты поставщика:\n" + "\n".join(
        f"• {a.number}: {a.status}, корректировка {money(a.total_delta)} ₸" for a in acts
    )


async def _corrected_sum_answer(session: AsyncSession) -> str:
    act = await session.scalar(select(MvpDiscrepancyAct).order_by(MvpDiscrepancyAct.created_at.desc()))
    if not act:
        return "Пока актов нет, итоговая сумма не рассчитывалась."
    return f"💰 Последний акт: корректировка {money(act.total_delta)} ₸, итоговая сумма {money(act.corrected_sum)} ₸."


def _uuid_or_none(value) -> UUID | None:
    if not value:
        return None
    try:
        return UUID(str(value))
    except ValueError:
        return None


def money(value: Decimal) -> str:
    sign = "-" if Decimal(value) < 0 else ""
    return sign + f"{abs(Decimal(value)):,.0f}".replace(",", " ")


def _fallback() -> str:
    return (
        "🤖 Я могу ответить:\n"
        "• какие накладные у магазина?\n"
        "• какие акты у поставщика?\n"
        "• сколько расхождений?\n"
        "• как принять накладную?\n"
        "• как зафиксировать брак?\n"
        "• как найти товар по фото?\n"
        "• какая сумма после корректировки?\n"
        "• что есть в базе?"
    )
