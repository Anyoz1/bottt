from datetime import date
from decimal import Decimal, InvalidOperation

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.db.models import Company, Invoice, InvoiceDocument, InvoiceItem, User
from app.enums import CompanyType, InvoiceStatus, UserRole


def money(value: str | int | float | Decimal) -> Decimal:
    try:
        return Decimal(str(value).replace(",", ".")).quantize(Decimal("0.01"))
    except InvalidOperation as exc:
        raise ValueError("Введите число") from exc


def quantity(value: str | int | float | Decimal) -> Decimal:
    try:
        return Decimal(str(value).replace(",", ".")).quantize(Decimal("0.001"))
    except InvalidOperation as exc:
        raise ValueError("Введите количество") from exc


async def get_or_create_user(
    session: AsyncSession,
    telegram_id: int,
    username: str | None,
    full_name: str | None,
    role: UserRole | None = None,
) -> User | None:
    user = await session.scalar(select(User).where(User.telegram_id == telegram_id))
    if user or role is None:
        return user

    company_type = CompanyType.SUPPLIER if role == UserRole.SUPPLIER else CompanyType.CLIENT
    company_name = full_name or username or f"Компания {telegram_id}"
    company = Company(name=company_name, type=company_type)
    session.add(company)
    await session.flush()
    user = User(
        telegram_id=telegram_id,
        username=username,
        full_name=full_name,
        role=role,
        company_id=company.id,
    )
    session.add(user)
    await session.commit()
    await session.refresh(user)
    return user


async def create_invoice(
    session: AsyncSession,
    created_by: User,
    client_name: str,
    invoice_number: str,
    invoice_date: date,
    items: list[dict],
    status: InvoiceStatus = InvoiceStatus.INVOICE_CREATED,
    supplier_name: str | None = None,
) -> Invoice:
    invoice_items: list[InvoiceItem] = []
    total = Decimal("0")
    for item in items:
        qty = quantity(item["quantity"])
        price = money(item["price"])
        line_total = (qty * price).quantize(Decimal("0.01"))
        total += line_total
        invoice_items.append(
            InvoiceItem(
                product_name=item["name"],
                barcode=item.get("barcode"),
                expected_quantity=qty,
                unit_price=price,
                expected_total=line_total,
            )
        )

    if created_by.role == UserRole.SUPPLIER:
        company = await session.get(Company, created_by.company_id) if created_by.company_id else None
        real_supplier_name = supplier_name or (company.name if company else "Поставщик")
        supplier_company_id = created_by.company_id
        client_company_id = None
    else:
        real_supplier_name = supplier_name or "Тестовый поставщик"
        supplier_company_id = None
        client_company_id = created_by.company_id

    invoice = Invoice(
        supplier_company_id=supplier_company_id,
        client_company_id=client_company_id,
        supplier_name=real_supplier_name,
        client_name=client_name,
        invoice_number=invoice_number,
        invoice_date=invoice_date,
        status=status,
        total_amount=total.quantize(Decimal("0.01")),
        created_by_user_id=created_by.id,
        items=invoice_items,
    )
    session.add(invoice)
    await session.commit()
    return await get_invoice(session, invoice.id)


async def get_invoice(session: AsyncSession, invoice_id: int) -> Invoice:
    invoice = await session.scalar(
        select(Invoice)
        .where(Invoice.id == invoice_id)
        .options(selectinload(Invoice.items), selectinload(Invoice.discrepancy_act))
    )
    if invoice is None:
        raise ValueError("Накладная не найдена")
    return invoice


async def list_user_invoices(session: AsyncSession, user: User) -> list[Invoice]:
    stmt = select(Invoice).options(selectinload(Invoice.items)).order_by(Invoice.created_at.desc())
    if user.role == UserRole.SUPPLIER:
        stmt = stmt.where(Invoice.supplier_company_id == user.company_id)
    else:
        stmt = stmt.where(Invoice.status.in_([InvoiceStatus.SHIPPED, InvoiceStatus.RECOGNIZED, InvoiceStatus.CHECKING]))
    return list(await session.scalars(stmt))


async def list_invoices_by_status(session: AsyncSession, statuses: list[InvoiceStatus]) -> list[Invoice]:
    return list(
        await session.scalars(
            select(Invoice).where(Invoice.status.in_(statuses)).options(selectinload(Invoice.items)).order_by(Invoice.id.desc())
        )
    )


async def ship_invoice(session: AsyncSession, invoice_id: int) -> Invoice:
    invoice = await get_invoice(session, invoice_id)
    invoice.status = InvoiceStatus.SHIPPED
    await session.commit()
    return invoice


async def save_document(
    session: AsyncSession,
    uploaded_by_user_id: int,
    telegram_file_id: str,
    file_type: str,
    raw_result_json: dict | None = None,
) -> InvoiceDocument:
    document = InvoiceDocument(
        uploaded_by_user_id=uploaded_by_user_id,
        telegram_file_id=telegram_file_id,
        file_type=file_type,
        ocr_status="MOCK_RECOGNIZED" if raw_result_json else "UPLOADED",
        raw_result_json=raw_result_json,
    )
    session.add(document)
    await session.commit()
    await session.refresh(document)
    return document


async def attach_document_to_invoice(session: AsyncSession, document_id: int, invoice_id: int) -> None:
    document = await session.get(InvoiceDocument, document_id)
    if document:
        document.invoice_id = invoice_id
        await session.commit()


def format_invoice(invoice: Invoice) -> str:
    lines = [
        f"Накладная #{invoice.id}",
        f"Поставщик: {invoice.supplier_name}",
        f"Клиент: {invoice.client_name}",
        f"Номер: {invoice.invoice_number}",
        f"Дата: {invoice.invoice_date:%d.%m.%Y}",
        f"Статус: {invoice.status.value}",
        "",
        "Товары:",
    ]
    for idx, item in enumerate(invoice.items, 1):
        lines.append(
            f"{idx}. {item.product_name} | ожид.: {item.expected_quantity:g} | "
            f"цена: {item.unit_price:g} | итог: {item.expected_total:g}"
        )
    lines.append(f"\nИтого: {invoice.total_amount:g}")
    return "\n".join(lines)


def mock_ocr_payload() -> dict:
    return {
        "supplier_name": "Тестовый поставщик",
        "invoice_number": "OCR-001",
        "invoice_date": date.today().isoformat(),
        "client_name": "Магазин",
        "items": [
            {"name": "Молоко 3.2%", "barcode": None, "quantity": "10", "price": "450"},
            {"name": "Хлеб", "barcode": None, "quantity": "20", "price": "180"},
            {"name": "Coca-Cola 1L", "barcode": None, "quantity": "12", "price": "600"},
        ],
    }
