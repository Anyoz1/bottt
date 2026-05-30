from decimal import Decimal

from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import AcceptanceItem, DiscrepancyItem, Invoice, InvoiceItem
from app.enums import AcceptanceStatus, DiscrepancyType, InvoiceStatus
from app.services.discrepancy_service import add_discrepancy


async def accept_full(session: AsyncSession, invoice_item: InvoiceItem) -> None:
    session.add(
        AcceptanceItem(
            invoice_item_id=invoice_item.id,
            actual_quantity=invoice_item.expected_quantity,
            accepted_quantity=invoice_item.expected_quantity,
            status=AcceptanceStatus.ACCEPTED,
        )
    )
    await session.flush()


async def add_shortage(session: AsyncSession, invoice: Invoice, invoice_item: InvoiceItem, actual_quantity: Decimal) -> None:
    difference = Decimal(invoice_item.expected_quantity) - actual_quantity
    amount = (difference * Decimal(invoice_item.unit_price)).quantize(Decimal("0.01"))
    session.add(
        AcceptanceItem(
            invoice_item_id=invoice_item.id,
            actual_quantity=actual_quantity,
            accepted_quantity=actual_quantity,
            status=AcceptanceStatus.SHORTAGE,
        )
    )
    await add_discrepancy(
        session,
        invoice,
        DiscrepancyItem(
            invoice_item_id=invoice_item.id,
            type=DiscrepancyType.SHORTAGE,
            expected_quantity=invoice_item.expected_quantity,
            actual_quantity=actual_quantity,
            difference_quantity=difference,
            unit_price=invoice_item.unit_price,
            difference_amount=amount,
            comment="Недостача",
        ),
    )


async def add_substitution(
    session: AsyncSession,
    invoice: Invoice,
    invoice_item: InvoiceItem,
    replacement_name: str,
    actual_quantity: Decimal,
) -> None:
    amount = (actual_quantity * Decimal(invoice_item.unit_price)).quantize(Decimal("0.01"))
    session.add(
        AcceptanceItem(
            invoice_item_id=invoice_item.id,
            actual_quantity=actual_quantity,
            accepted_quantity=Decimal("0"),
            status=AcceptanceStatus.SUBSTITUTION,
        )
    )
    await add_discrepancy(
        session,
        invoice,
        DiscrepancyItem(
            invoice_item_id=invoice_item.id,
            type=DiscrepancyType.SUBSTITUTION,
            expected_quantity=invoice_item.expected_quantity,
            actual_quantity=actual_quantity,
            difference_quantity=actual_quantity,
            unit_price=invoice_item.unit_price,
            difference_amount=amount,
            replacement_product_name=replacement_name,
            comment="Пересорт",
        ),
    )


async def add_damaged(
    session: AsyncSession,
    invoice: Invoice,
    invoice_item: InvoiceItem,
    damaged_quantity: Decimal,
    photo_file_id: str,
) -> None:
    amount = (damaged_quantity * Decimal(invoice_item.unit_price)).quantize(Decimal("0.01"))
    session.add(
        AcceptanceItem(
            invoice_item_id=invoice_item.id,
            actual_quantity=invoice_item.expected_quantity,
            accepted_quantity=Decimal(invoice_item.expected_quantity) - damaged_quantity,
            status=AcceptanceStatus.DAMAGED,
        )
    )
    await add_discrepancy(
        session,
        invoice,
        DiscrepancyItem(
            invoice_item_id=invoice_item.id,
            type=DiscrepancyType.DAMAGED,
            expected_quantity=invoice_item.expected_quantity,
            actual_quantity=damaged_quantity,
            difference_quantity=damaged_quantity,
            unit_price=invoice_item.unit_price,
            difference_amount=amount,
            photo_file_id=photo_file_id,
            comment="Брак",
        ),
    )


async def add_surplus(
    session: AsyncSession,
    invoice: Invoice,
    product_name: str,
    actual_quantity: Decimal,
    unit_price: Decimal,
) -> None:
    amount = (actual_quantity * unit_price).quantize(Decimal("0.01"))
    await add_discrepancy(
        session,
        invoice,
        DiscrepancyItem(
            invoice_item_id=None,
            type=DiscrepancyType.SURPLUS,
            expected_quantity=Decimal("0"),
            actual_quantity=actual_quantity,
            difference_quantity=actual_quantity,
            unit_price=unit_price,
            difference_amount=amount,
            replacement_product_name=product_name,
            comment="Излишек",
        ),
    )


async def finish_without_discrepancies(session: AsyncSession, invoice: Invoice) -> None:
    invoice.status = InvoiceStatus.ACCEPTED
    await session.commit()
