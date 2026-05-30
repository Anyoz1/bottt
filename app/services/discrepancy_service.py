from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.db.models import DiscrepancyAct, DiscrepancyItem, Invoice
from app.enums import DiscrepancyActStatus, InvoiceStatus


async def get_or_create_act(session: AsyncSession, invoice: Invoice) -> DiscrepancyAct:
    act = await session.scalar(
        select(DiscrepancyAct).where(DiscrepancyAct.invoice_id == invoice.id).options(selectinload(DiscrepancyAct.items))
    )
    if act:
        return act
    act = DiscrepancyAct(invoice_id=invoice.id, status=DiscrepancyActStatus.CREATED)
    session.add(act)
    await session.flush()
    return act


async def add_discrepancy(session: AsyncSession, invoice: Invoice, item: DiscrepancyItem) -> DiscrepancyAct:
    act = await get_or_create_act(session, invoice)
    item.discrepancy_act_id = act.id
    act.total_difference_amount = Decimal(act.total_difference_amount or 0) + Decimal(item.difference_amount or 0)
    invoice.status = InvoiceStatus.DISCREPANCY_CREATED
    session.add(item)
    await session.commit()
    await session.refresh(act, ["items"])
    return act


async def list_acts(session: AsyncSession) -> list[DiscrepancyAct]:
    return list(
        await session.scalars(
            select(DiscrepancyAct)
            .options(selectinload(DiscrepancyAct.items), selectinload(DiscrepancyAct.invoice))
            .order_by(DiscrepancyAct.created_at.desc())
        )
    )


async def get_act(session: AsyncSession, act_id: int) -> DiscrepancyAct:
    act = await session.scalar(
        select(DiscrepancyAct)
        .where(DiscrepancyAct.id == act_id)
        .options(selectinload(DiscrepancyAct.items), selectinload(DiscrepancyAct.invoice))
    )
    if act is None:
        raise ValueError("Акт не найден")
    return act


async def approve_act(session: AsyncSession, act_id: int) -> None:
    act = await get_act(session, act_id)
    act.status = DiscrepancyActStatus.APPROVED
    act.invoice.status = InvoiceStatus.DISCREPANCY_APPROVED
    await session.commit()


async def reject_act(session: AsyncSession, act_id: int, comment: str) -> None:
    act = await get_act(session, act_id)
    act.status = DiscrepancyActStatus.REJECTED
    act.supplier_comment = comment
    act.invoice.status = InvoiceStatus.DISCREPANCY_REJECTED
    await session.commit()


def format_act(act: DiscrepancyAct) -> str:
    invoice = act.invoice
    lines = [
        f"Акт расхождений #{act.id}",
        f"Накладная: {invoice.invoice_number}",
        f"Поставщик: {invoice.supplier_name}",
        f"Клиент: {invoice.client_name}",
        f"Статус: {act.status.value}",
        "",
        "Расхождения:",
    ]
    if not act.items:
        lines.append("Нет позиций")
    for idx, item in enumerate(act.items, 1):
        lines.append(
            f"{idx}. {item.type.value}: ожид. {item.expected_quantity:g}, факт {item.actual_quantity:g}, "
            f"разница {item.difference_quantity:g}, сумма {item.difference_amount:g}"
        )
        if item.replacement_product_name:
            lines.append(f"   Фактически: {item.replacement_product_name}")
        if item.comment:
            lines.append(f"   Комментарий: {item.comment}")
        if item.photo_file_id:
            lines.append(f"   Фото file_id: {item.photo_file_id}")
    lines.append(f"\nИтого расхождение: {act.total_difference_amount:g}")
    if act.supplier_comment:
        lines.append(f"Комментарий поставщика: {act.supplier_comment}")
    return "\n".join(lines)
