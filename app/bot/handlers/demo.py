from decimal import Decimal

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.types import CallbackQuery, Message
from sqlalchemy import func, select
from sqlalchemy.orm import selectinload

from app.bot.keyboards import (
    act_list_keyboard,
    back_menu_keyboard,
    invoice_actions_keyboard,
    invoice_detail_keyboard,
    invoice_list_keyboard,
    shop_keyboard,
    shops_list_keyboard,
    universal_menu,
)
from app.db.models import Company, DiscrepancyAct, Invoice, InvoiceItem, Product
from app.db.seed_demo import seed_demo_data
from app.db.session import async_session_maker
from app.enums import CompanyType, DiscrepancyActStatus, DiscrepancyType, InvoiceStatus
from app.services.acceptance_service import accept_full, finish_without_discrepancies
from app.services.discrepancy_service import get_or_create_act, list_acts
from app.services.invoice_service import get_invoice

router = Router()

EMPTY_TEXT = "Пока данных нет. Нажмите /demo, чтобы создать тестовые данные."


def welcome_text() -> str:
    return (
        "Smart Acceptance — MVP для приёмки накладных.\n"
        "Здесь можно:\n"
        "— создать накладную\n"
        "— принять товар\n"
        "— зафиксировать недостачу, пересорт или брак\n"
        "— сформировать акт расхождений\n"
        "— посмотреть магазины, поставщиков и товары\n"
        "— спросить агента, что есть в базе"
    )


def help_text() -> str:
    return (
        "ℹ️ Помощь\n\n"
        "Команды:\n"
        "/start — главное меню\n"
        "/help — помощь\n"
        "/demo — создать фейковые данные\n"
        "/agent — агент поддержки\n"
        "/shops — список магазинов\n"
        "/suppliers — список поставщиков\n"
        "/invoices — все накладные\n"
        "/acts — акты расхождений\n"
        "/products — товары\n\n"
        "Для демо начните с /demo, затем откройте «📦 Накладные»."
    )


@router.message(Command("help"))
@router.message(F.text == "ℹ️ Помощь")
async def show_help(message: Message) -> None:
    await message.answer(help_text(), reply_markup=universal_menu())


@router.callback_query(F.data == "menu_help")
async def show_help_cb(callback: CallbackQuery) -> None:
    await callback.message.answer(help_text(), reply_markup=universal_menu())
    await callback.answer()


@router.callback_query(F.data == "back_menu")
async def back_menu(callback: CallbackQuery) -> None:
    await callback.message.answer("Главное меню. Выберите раздел:", reply_markup=universal_menu())
    await callback.answer()


@router.message(Command("demo"))
@router.message(F.text == "📊 Демо-данные")
async def seed_demo(message: Message) -> None:
    async with async_session_maker() as session:
        invoice = await seed_demo_data(session)
    await message.answer(
        f"📄 Демо-накладная {invoice.invoice_number} готова.\n"
        "Откройте: 🏪 Я магазин → 📦 Мои накладные",
        reply_markup=universal_menu(),
    )


@router.callback_query(F.data == "demo_seed")
async def seed_demo_cb(callback: CallbackQuery) -> None:
    async with async_session_maker() as session:
        invoice = await seed_demo_data(session)
    await callback.message.answer(
        f"📄 Демо-накладная {invoice.invoice_number} готова.\n"
        "Откройте: 🏪 Я магазин → 📦 Мои накладные",
        reply_markup=universal_menu(),
    )
    await callback.answer()


@router.message(Command("shops"))
@router.message(F.text == "🏪 Магазины")
async def shops(message: Message) -> None:
    async with async_session_maker() as session:
        shop_rows = list(await session.scalars(select(Company).where(Company.type == CompanyType.CLIENT).order_by(Company.name)))
    if not shop_rows:
        await message.answer(EMPTY_TEXT, reply_markup=back_menu_keyboard())
        return
    text = await _shops_text()
    await message.answer(text, reply_markup=shops_list_keyboard(shop_rows))


@router.message(Command("suppliers"))
@router.message(F.text == "🚚 Поставщики")
async def suppliers(message: Message) -> None:
    async with async_session_maker() as session:
        rows = list(await session.scalars(select(Company).where(Company.type == CompanyType.SUPPLIER).order_by(Company.name)))
        if not rows:
            await message.answer(EMPTY_TEXT, reply_markup=back_menu_keyboard())
            return
        lines = ["🚚 Поставщики:\n"]
        for idx, supplier in enumerate(rows, 1):
            invoices_count = await session.scalar(
                select(func.count(Invoice.id)).where(
                    (Invoice.supplier_company_id == supplier.id) | (Invoice.supplier_name == supplier.name)
                )
            )
            shipped_count = await session.scalar(
                select(func.count(Invoice.id)).where(
                    ((Invoice.supplier_company_id == supplier.id) | (Invoice.supplier_name == supplier.name))
                    & (Invoice.status == InvoiceStatus.SHIPPED)
                )
            )
            acts_count = await session.scalar(
                select(func.count(DiscrepancyAct.id))
                .join(Invoice)
                .where((Invoice.supplier_company_id == supplier.id) | (Invoice.supplier_name == supplier.name))
            )
            lines.append(
                f"{idx}. {supplier.name}\n"
                f"   Накладные: {invoices_count or 0}\n"
                f"   Отгружено: {shipped_count or 0}\n"
                f"   Акты расхождений: {acts_count or 0}\n"
            )
    await message.answer("\n".join(lines), reply_markup=back_menu_keyboard())


@router.message(Command("invoices"))
@router.message(F.text == "📦 Накладные")
async def invoices(message: Message) -> None:
    await _send_invoices(message)


@router.callback_query(F.data == "list_invoices")
async def invoices_cb(callback: CallbackQuery) -> None:
    await _send_invoices(callback.message)
    await callback.answer()


@router.message(Command("acts"))
@router.message(F.text == "⚠️ Акты расхождений")
async def acts(message: Message) -> None:
    async with async_session_maker() as session:
        rows = await list_acts(session)
    if not rows:
        await message.answer(EMPTY_TEXT, reply_markup=back_menu_keyboard())
        return
    await message.answer(_acts_text(rows), reply_markup=act_list_keyboard(rows))


@router.message(Command("products"))
@router.message(F.text == "🔎 Товары / штрихкод")
async def products(message: Message) -> None:
    async with async_session_maker() as session:
        rows = list(await session.scalars(select(Product).order_by(Product.name).limit(50)))
    if not rows:
        await message.answer(EMPTY_TEXT, reply_markup=back_menu_keyboard())
        return
    text = "🔎 Товары:\n\n" + "\n".join(
        f"{idx}. {p.name}\n   Штрихкод: {p.barcode or '-'}\n   SKU: {p.sku or '-'}" for idx, p in enumerate(rows, 1)
    )
    await message.answer(text, reply_markup=back_menu_keyboard())


@router.message(F.text == "✅ Приёмка")
async def acceptance_menu(message: Message) -> None:
    async with async_session_maker() as session:
        rows = list(
            await session.scalars(
                select(Invoice)
                .where(Invoice.status.in_([InvoiceStatus.SHIPPED, InvoiceStatus.RECOGNIZED, InvoiceStatus.DISCREPANCY_CREATED]))
                .order_by(Invoice.invoice_date.desc(), Invoice.id.desc())
                .options(selectinload(Invoice.items))
            )
        )
    if not rows:
        await message.answer(EMPTY_TEXT, reply_markup=back_menu_keyboard())
        return
    await message.answer("✅ Выберите накладную для приёмки:", reply_markup=invoice_list_keyboard(rows, "accept_invoice"))


@router.callback_query(F.data.startswith("demo_invoice:"))
async def invoice_detail(callback: CallbackQuery) -> None:
    invoice_id = int(callback.data.split(":")[1])
    async with async_session_maker() as session:
        invoice = await session.scalar(
            select(Invoice)
            .where(Invoice.id == invoice_id)
            .options(selectinload(Invoice.items), selectinload(Invoice.discrepancy_act))
        )
        if invoice is None:
            await callback.message.answer("Накладная не найдена.", reply_markup=back_menu_keyboard())
            await callback.answer()
            return
        act_id = invoice.discrepancy_act.id if invoice.discrepancy_act else None
    await callback.message.answer(_invoice_card(invoice), reply_markup=invoice_detail_keyboard(invoice.id, act_id))
    await callback.answer()


@router.callback_query(F.data.startswith("accept_all:"))
async def accept_all(callback: CallbackQuery) -> None:
    invoice_id = int(callback.data.split(":")[1])
    async with async_session_maker() as session:
        invoice = await get_invoice(session, invoice_id)
        for item in invoice.items:
            await accept_full(session, item)
        await finish_without_discrepancies(session, invoice)
    await callback.message.answer("✅ Накладная принята полностью. Статус ACCEPTED.", reply_markup=back_menu_keyboard())
    await callback.answer()


@router.callback_query(F.data.startswith("create_act:"))
async def create_empty_act(callback: CallbackQuery) -> None:
    invoice_id = int(callback.data.split(":")[1])
    async with async_session_maker() as session:
        invoice = await get_invoice(session, invoice_id)
        act = await get_or_create_act(session, invoice)
        invoice.status = InvoiceStatus.DISCREPANCY_CREATED
        await session.commit()
    await callback.message.answer(f"⚠️ Акт #{act.id} создан. Теперь можно фиксировать расхождения через приёмку.", reply_markup=back_menu_keyboard())
    await callback.answer()


@router.callback_query(F.data.startswith("edit_items:"))
async def edit_items(callback: CallbackQuery) -> None:
    await callback.message.answer(
        "✏️ В MVP позиции можно исправить через сценарий OCR: загрузите документ, нажмите «Исправить» и подтвердите новую накладную.",
        reply_markup=back_menu_keyboard(),
    )
    await callback.answer()


@router.callback_query(F.data.startswith("shop:"))
async def shop_open(callback: CallbackQuery) -> None:
    company_id = int(callback.data.split(":")[1])
    async with async_session_maker() as session:
        company = await session.get(Company, company_id)
    if not company:
        await callback.message.answer("Магазин не найден.", reply_markup=back_menu_keyboard())
    else:
        await callback.message.answer(f"🏪 {company.name}\nВыберите действие:", reply_markup=shop_keyboard(company.id))
    await callback.answer()


@router.callback_query(F.data.startswith("shop_invoices:"))
async def shop_invoices(callback: CallbackQuery) -> None:
    company_id = int(callback.data.split(":")[1])
    async with async_session_maker() as session:
        company = await session.get(Company, company_id)
        rows = list(
            await session.scalars(
                select(Invoice)
                .where((Invoice.client_company_id == company_id) | (Invoice.client_name == (company.name if company else "")))
                .order_by(Invoice.invoice_date.desc(), Invoice.id.desc())
                .options(selectinload(Invoice.items))
            )
        )
    if not rows:
        await callback.message.answer(EMPTY_TEXT, reply_markup=back_menu_keyboard())
    else:
        await callback.message.answer("📦 Накладные магазина:", reply_markup=invoice_list_keyboard(rows, "demo_invoice"))
    await callback.answer()


@router.callback_query(F.data.startswith("shop_acts:"))
async def shop_acts(callback: CallbackQuery) -> None:
    company_id = int(callback.data.split(":")[1])
    async with async_session_maker() as session:
        company = await session.get(Company, company_id)
        rows = list(
            await session.scalars(
                select(DiscrepancyAct)
                .join(Invoice)
                .where((Invoice.client_company_id == company_id) | (Invoice.client_name == (company.name if company else "")))
                .options(selectinload(DiscrepancyAct.invoice), selectinload(DiscrepancyAct.items))
            )
        )
    if not rows:
        await callback.message.answer(EMPTY_TEXT, reply_markup=back_menu_keyboard())
    else:
        await callback.message.answer(_acts_text(rows), reply_markup=act_list_keyboard(rows))
    await callback.answer()


async def _send_invoices(message: Message) -> None:
    async with async_session_maker() as session:
        rows = list(
            await session.scalars(
                select(Invoice).order_by(Invoice.invoice_date.desc(), Invoice.id.desc()).options(selectinload(Invoice.items))
            )
        )
    if not rows:
        await message.answer(EMPTY_TEXT, reply_markup=back_menu_keyboard())
        return
    for invoice in rows[:20]:
        await message.answer(_invoice_summary(invoice), reply_markup=invoice_actions_keyboard(invoice.id))


async def _shops_text() -> str:
    async with async_session_maker() as session:
        shops = list(await session.scalars(select(Company).where(Company.type == CompanyType.CLIENT).order_by(Company.name)))
        if not shops:
            return EMPTY_TEXT
        lines = ["🏪 Магазины:\n"]
        for idx, shop in enumerate(shops, 1):
            invoices_count = await session.scalar(
                select(func.count(Invoice.id)).where((Invoice.client_company_id == shop.id) | (Invoice.client_name == shop.name))
            )
            acts_count = await session.scalar(
                select(func.count(DiscrepancyAct.id))
                .join(Invoice)
                .where((Invoice.client_company_id == shop.id) | (Invoice.client_name == shop.name))
            )
            lines.append(
                f"{idx}. {shop.name}\n"
                f"   Входящие накладные: {invoices_count or 0}\n"
                f"   Акты расхождений: {acts_count or 0}\n"
            )
    return "\n".join(lines)


def _invoice_summary(invoice: Invoice) -> str:
    return (
        f"📦 {invoice.invoice_number}\n"
        f"Поставщик: {invoice.supplier_name}\n"
        f"Магазин: {invoice.client_name}\n"
        f"Статус: {invoice.status.value}\n"
        f"Сумма: {invoice.total_amount:g} ₸\n\n"
        "Выберите, что хотите сделать:"
    )


def _invoice_card(invoice: Invoice) -> str:
    lines = [
        f"📄 Накладная {invoice.invoice_number}",
        f"Дата: {invoice.invoice_date:%d.%m.%Y}",
        f"Поставщик: {invoice.supplier_name}",
        f"Магазин: {invoice.client_name}",
        f"Статус: {invoice.status.value}",
        "",
        "Товары:",
    ]
    for idx, item in enumerate(invoice.items, 1):
        lines.append(
            f"{idx}. {item.product_name}\n"
            f"   Кол-во: {item.expected_quantity:g}\n"
            f"   Цена: {item.unit_price:g} ₸\n"
            f"   Сумма: {item.expected_total:g} ₸"
        )
    lines.append(f"\nИтого: {invoice.total_amount:g} ₸")
    return "\n".join(lines)


def _acts_text(acts: list[DiscrepancyAct]) -> str:
    lines = ["⚠️ Акты расхождений:\n"]
    for act in acts:
        invoice = act.invoice
        lines.append(
            f"Акт #{act.id}\n"
            f"Накладная: {invoice.invoice_number}\n"
            f"Поставщик: {invoice.supplier_name}\n"
            f"Магазин: {invoice.client_name}\n"
            f"Статус: {act.status.value}\n"
            f"Сумма расхождения: {act.total_difference_amount:g} ₸"
        )
        if act.items:
            lines.append("Проблемы:")
            for item in act.items:
                lines.append(
                    f"• {item.type.value}: ожидали {item.expected_quantity:g}, факт {item.actual_quantity:g}, "
                    f"сумма {item.difference_amount:g} ₸"
                )
                if item.replacement_product_name:
                    lines.append(f"  Фактически: {item.replacement_product_name}")
        lines.append("")
    return "\n".join(lines)
