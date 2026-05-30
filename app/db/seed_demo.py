import asyncio
from datetime import date
from decimal import Decimal

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.db.models import (
    AppUser,
    Counterparty,
    MvpInvoice,
    MvpInvoiceItem,
    MvpAcceptance,
    MvpAcceptanceItemCheck,
    MvpDiscrepancy,
    MvpDiscrepancyAct,
    MvpProduct,
    Order,
    OrderItem,
    Organization,
    Stock,
)
from app.db.session import async_session_maker

STORE_NAME = 'Магазин у дома "Береке"'
SUPPLIER_NAME = "ТОО FreshFood Distribution"
DEMO_INVOICE_NUMBER = "INV-DEMO-001"
DEMO_SHOP = STORE_NAME.replace('"', "")
DEMO_SUPPLIER = SUPPLIER_NAME

PRODUCTS = [
    ("Молоко 3.2%", "4870000000011", "MILK-32", Decimal("450"), Decimal("20")),
    ("Хлеб пшеничный", "4870000000028", "BREAD-01", Decimal("180"), Decimal("30")),
    ("Coca-Cola 1L", "4870000000035", "COLA-1L", Decimal("600"), Decimal("24")),
    ("Йогурт клубничный", "4870000000042", "YOG-STRAW", Decimal("350"), Decimal("0")),
    ("Масло сливочное", "4870000000059", "BUTTER-01", Decimal("1200"), Decimal("0")),
]
DEMO_ITEMS = [(name, barcode, qty, price) for name, barcode, _, price, qty in PRODUCTS[:3]]


async def seed_demo_data(session: AsyncSession) -> MvpInvoice:
    store = await _get_or_create_org(session, STORE_NAME, "store", "990101001111")
    supplier = await _get_or_create_org(session, SUPPLIER_NAME, "distributor", "880202002222")
    await _get_or_create_counterparty(session, store.id, supplier.id)
    store_user = await _get_or_create_user(session, store.id, "store@demo.kz", "store", "Сотрудник магазина")
    await _get_or_create_user(session, supplier.id, "supplier@demo.kz", "distributor", "Менеджер поставщика")

    product_by_barcode: dict[str, MvpProduct] = {}
    for name, barcode, sku, _, _ in PRODUCTS:
        product = await session.scalar(
            select(MvpProduct).where(MvpProduct.organization_id == supplier.id, MvpProduct.barcode == barcode)
        )
        if product is None:
            product = MvpProduct(organization_id=supplier.id, sku=sku, barcode=barcode, name=name)
            session.add(product)
            await session.flush()
        product_by_barcode[barcode] = product
        stock = await session.scalar(select(Stock).where(Stock.organization_id == store.id, Stock.product_id == product.id))
        if stock is None:
            session.add(Stock(organization_id=store.id, product_id=product.id, quantity=Decimal("0")))

    invoice = await session.scalar(
        select(MvpInvoice)
        .where(MvpInvoice.invoice_number == DEMO_INVOICE_NUMBER)
        .options(selectinload(MvpInvoice.items), selectinload(MvpInvoice.order).selectinload(Order.items))
    )
    if invoice:
        invoice.order.status = "shipped"
        invoice.ocr_status = "confirmed"
        acceptances = list(await session.scalars(select(MvpAcceptance).where(MvpAcceptance.invoice_id == invoice.id)))
        for acceptance in acceptances:
            await session.execute(delete(MvpDiscrepancyAct).where(MvpDiscrepancyAct.acceptance_id == acceptance.id))
            await session.execute(delete(MvpDiscrepancy).where(MvpDiscrepancy.acceptance_id == acceptance.id))
            await session.execute(delete(MvpAcceptanceItemCheck).where(MvpAcceptanceItemCheck.acceptance_id == acceptance.id))
            await session.delete(acceptance)
        await session.commit()
        return invoice

    order = Order(store_org_id=store.id, supplier_org_id=supplier.id, status="shipped", created_by=store_user.id)
    session.add(order)
    await session.flush()

    total = Decimal("0")
    for name, barcode, _, price, qty in PRODUCTS[:3]:
        product = product_by_barcode[barcode]
        session.add(OrderItem(order_id=order.id, product_id=product.id, name=name, qty_ordered=qty, price=price))
        total += (qty * price).quantize(Decimal("0.01"))

    invoice = MvpInvoice(
        order_id=order.id,
        supplier_name=supplier.name,
        invoice_number=DEMO_INVOICE_NUMBER,
        invoice_date=date.today(),
        total_sum=total,
        ocr_status="confirmed",
        raw_ocr_json={"source": "seed_demo"},
    )
    session.add(invoice)
    await session.flush()

    for name, barcode, _, price, qty in PRODUCTS[:3]:
        product = product_by_barcode[barcode]
        session.add(
            MvpInvoiceItem(
                invoice_id=invoice.id,
                product_id=product.id,
                name=name,
                barcode=barcode,
                qty=qty,
                price=price,
                line_total=(qty * price).quantize(Decimal("0.01")),
                confidence=0.99,
            )
        )

    await session.commit()
    await session.refresh(invoice)
    return invoice


async def _get_or_create_org(session: AsyncSession, name: str, org_type: str, inn: str) -> Organization:
    org = await session.scalar(select(Organization).where(Organization.name == name))
    if org:
        org.org_type = org_type
        org.inn = inn
        return org
    org = Organization(name=name, org_type=org_type, inn=inn)
    session.add(org)
    await session.flush()
    return org


async def _get_or_create_counterparty(session: AsyncSession, store_id, supplier_id) -> Counterparty:
    cp = await session.scalar(
        select(Counterparty).where(Counterparty.store_org_id == store_id, Counterparty.supplier_org_id == supplier_id)
    )
    if cp:
        return cp
    cp = Counterparty(store_org_id=store_id, supplier_org_id=supplier_id)
    session.add(cp)
    await session.flush()
    return cp


async def _get_or_create_user(session: AsyncSession, org_id, email: str, role: str, full_name: str) -> AppUser:
    user = await session.scalar(select(AppUser).where(AppUser.email == email))
    if user:
        user.organization_id = org_id
        user.role = role
        user.full_name = full_name
        return user
    user = AppUser(organization_id=org_id, email=email, role=role, full_name=full_name)
    session.add(user)
    await session.flush()
    return user


async def main() -> None:
    async with async_session_maker() as session:
        invoice = await seed_demo_data(session)
    print(f"Demo data ready: {invoice.invoice_number}, total {invoice.total_sum:g}.")


if __name__ == "__main__":
    asyncio.run(main())
