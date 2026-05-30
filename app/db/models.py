import uuid
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import BigInteger, Boolean, Date, DateTime, Float, ForeignKey, Numeric, String, Text, UniqueConstraint, func
from sqlalchemy import Enum as SAEnum
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.session import Base
from app.enums import (
    AcceptanceStatus,
    CompanyType,
    DiscrepancyActStatus,
    DiscrepancyType,
    InvoiceStatus,
    UserRole,
)


def enum_column(enum_cls, **kwargs):
    return mapped_column(SAEnum(enum_cls, native_enum=False, validate_strings=True), **kwargs)


class Company(Base):
    __tablename__ = "companies"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(255))
    type: Mapped[CompanyType] = enum_column(CompanyType)
    bin: Mapped[str | None] = mapped_column(String(32), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    users: Mapped[list["User"]] = relationship(back_populates="company")


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    telegram_id: Mapped[int] = mapped_column(BigInteger, unique=True, index=True)
    username: Mapped[str | None] = mapped_column(String(255), nullable=True)
    full_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    role: Mapped[UserRole] = enum_column(UserRole)
    company_id: Mapped[int | None] = mapped_column(ForeignKey("companies.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    company: Mapped[Company | None] = relationship(back_populates="users")


class Invoice(Base):
    __tablename__ = "invoices"

    id: Mapped[int] = mapped_column(primary_key=True)
    supplier_company_id: Mapped[int | None] = mapped_column(ForeignKey("companies.id"), nullable=True)
    client_company_id: Mapped[int | None] = mapped_column(ForeignKey("companies.id"), nullable=True)
    supplier_name: Mapped[str] = mapped_column(String(255))
    client_name: Mapped[str] = mapped_column(String(255))
    invoice_number: Mapped[str] = mapped_column(String(120), index=True)
    invoice_date: Mapped[date] = mapped_column(Date)
    status: Mapped[InvoiceStatus] = enum_column(InvoiceStatus, default=InvoiceStatus.NEW)
    total_amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=Decimal("0"))
    created_by_user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    items: Mapped[list["InvoiceItem"]] = relationship(back_populates="invoice", cascade="all, delete-orphan")
    documents: Mapped[list["InvoiceDocument"]] = relationship(back_populates="invoice")
    discrepancy_act: Mapped["DiscrepancyAct | None"] = relationship(back_populates="invoice")


class InvoiceItem(Base):
    __tablename__ = "invoice_items"

    id: Mapped[int] = mapped_column(primary_key=True)
    invoice_id: Mapped[int] = mapped_column(ForeignKey("invoices.id", ondelete="CASCADE"), index=True)
    product_name: Mapped[str] = mapped_column(String(255))
    barcode: Mapped[str | None] = mapped_column(String(120), nullable=True)
    expected_quantity: Mapped[Decimal] = mapped_column(Numeric(12, 3))
    unit_price: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    expected_total: Mapped[Decimal] = mapped_column(Numeric(12, 2))

    invoice: Mapped[Invoice] = relationship(back_populates="items")
    acceptance_items: Mapped[list["AcceptanceItem"]] = relationship(back_populates="invoice_item")


class InvoiceDocument(Base):
    __tablename__ = "invoice_documents"

    id: Mapped[int] = mapped_column(primary_key=True)
    invoice_id: Mapped[int | None] = mapped_column(ForeignKey("invoices.id"), nullable=True)
    uploaded_by_user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    telegram_file_id: Mapped[str] = mapped_column(Text)
    file_type: Mapped[str] = mapped_column(String(20))
    ocr_status: Mapped[str] = mapped_column(String(40), default="UPLOADED")
    raw_result_json: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    invoice: Mapped[Invoice | None] = relationship(back_populates="documents")


class AcceptanceItem(Base):
    __tablename__ = "acceptance_items"

    id: Mapped[int] = mapped_column(primary_key=True)
    invoice_item_id: Mapped[int] = mapped_column(ForeignKey("invoice_items.id"))
    actual_quantity: Mapped[Decimal] = mapped_column(Numeric(12, 3))
    accepted_quantity: Mapped[Decimal] = mapped_column(Numeric(12, 3))
    status: Mapped[AcceptanceStatus] = enum_column(AcceptanceStatus, default=AcceptanceStatus.NOT_CHECKED)
    comment: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    invoice_item: Mapped[InvoiceItem] = relationship(back_populates="acceptance_items")


class DiscrepancyAct(Base):
    __tablename__ = "discrepancy_acts"

    id: Mapped[int] = mapped_column(primary_key=True)
    invoice_id: Mapped[int] = mapped_column(ForeignKey("invoices.id"), unique=True)
    status: Mapped[DiscrepancyActStatus] = enum_column(DiscrepancyActStatus, default=DiscrepancyActStatus.CREATED)
    total_difference_amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=Decimal("0"))
    client_comment: Mapped[str | None] = mapped_column(Text, nullable=True)
    supplier_comment: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    invoice: Mapped[Invoice] = relationship(back_populates="discrepancy_act")
    items: Mapped[list["DiscrepancyItem"]] = relationship(back_populates="act", cascade="all, delete-orphan")


class DiscrepancyItem(Base):
    __tablename__ = "discrepancy_items"

    id: Mapped[int] = mapped_column(primary_key=True)
    discrepancy_act_id: Mapped[int] = mapped_column(ForeignKey("discrepancy_acts.id", ondelete="CASCADE"))
    invoice_item_id: Mapped[int | None] = mapped_column(ForeignKey("invoice_items.id"), nullable=True)
    type: Mapped[DiscrepancyType] = enum_column(DiscrepancyType)
    expected_quantity: Mapped[Decimal] = mapped_column(Numeric(12, 3), default=Decimal("0"))
    actual_quantity: Mapped[Decimal] = mapped_column(Numeric(12, 3), default=Decimal("0"))
    difference_quantity: Mapped[Decimal] = mapped_column(Numeric(12, 3), default=Decimal("0"))
    unit_price: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=Decimal("0"))
    difference_amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=Decimal("0"))
    replacement_product_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    photo_file_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    comment: Mapped[str | None] = mapped_column(Text, nullable=True)

    act: Mapped[DiscrepancyAct] = relationship(back_populates="items")


class Product(Base):
    __tablename__ = "products"
    __table_args__ = (UniqueConstraint("barcode", name="uq_products_barcode"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(255))
    barcode: Mapped[str | None] = mapped_column(String(120), nullable=True, index=True)
    sku: Mapped[str | None] = mapped_column(String(120), nullable=True)
    image_file_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    category: Mapped[str | None] = mapped_column(String(120), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    stock_items: Mapped[list["StockItem"]] = relationship(back_populates="product")


class StockItem(Base):
    __tablename__ = "stock_items"

    id: Mapped[int] = mapped_column(primary_key=True)
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id"))
    company_id: Mapped[int | None] = mapped_column(ForeignKey("companies.id"), nullable=True)
    quantity: Mapped[Decimal] = mapped_column(Numeric(12, 3), default=Decimal("0"))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())

    product: Mapped[Product] = relationship(back_populates="stock_items")


def uuid_pk() -> Mapped[uuid.UUID]:
    return mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)


def uuid_fk(target: str, **kwargs):
    return mapped_column(UUID(as_uuid=True), ForeignKey(target), **kwargs)


class Organization(Base):
    __tablename__ = "organization"

    id: Mapped[uuid.UUID] = uuid_pk()
    name: Mapped[str] = mapped_column(Text, unique=True)
    org_type: Mapped[str] = mapped_column(String(32), index=True)
    inn: Mapped[str | None] = mapped_column(String(32), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class AppUser(Base):
    __tablename__ = "app_user"

    id: Mapped[uuid.UUID] = uuid_pk()
    organization_id: Mapped[uuid.UUID | None] = uuid_fk("organization.id", nullable=True)
    telegram_id: Mapped[int | None] = mapped_column(BigInteger, unique=True, nullable=True, index=True)
    email: Mapped[str | None] = mapped_column(Text, unique=True, nullable=True)
    password_hash: Mapped[str | None] = mapped_column(Text, nullable=True)
    role: Mapped[str] = mapped_column(String(32))
    full_name: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Counterparty(Base):
    __tablename__ = "counterparty"

    id: Mapped[uuid.UUID] = uuid_pk()
    store_org_id: Mapped[uuid.UUID] = uuid_fk("organization.id")
    supplier_org_id: Mapped[uuid.UUID] = uuid_fk("organization.id")


class MvpProduct(Base):
    __tablename__ = "product"

    id: Mapped[uuid.UUID] = uuid_pk()
    organization_id: Mapped[uuid.UUID] = uuid_fk("organization.id")
    sku: Mapped[str | None] = mapped_column(Text, nullable=True)
    barcode: Mapped[str | None] = mapped_column(Text, nullable=True, index=True)
    name: Mapped[str] = mapped_column(Text)
    unit: Mapped[str] = mapped_column(String(16), default="шт")
    image_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ProductEmbedding(Base):
    __tablename__ = "product_embedding"

    product_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("product.id"), primary_key=True)
    embedding: Mapped[list[float] | None] = mapped_column(JSONB, nullable=True)


class Stock(Base):
    __tablename__ = "stock"

    organization_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("organization.id"), primary_key=True)
    product_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("product.id"), primary_key=True)
    quantity: Mapped[Decimal] = mapped_column(Numeric(12, 3), default=Decimal("0"))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class Order(Base):
    __tablename__ = "orders"

    id: Mapped[uuid.UUID] = uuid_pk()
    store_org_id: Mapped[uuid.UUID] = uuid_fk("organization.id")
    supplier_org_id: Mapped[uuid.UUID] = uuid_fk("organization.id")
    status: Mapped[str] = mapped_column(String(32), default="new", index=True)
    created_by: Mapped[uuid.UUID | None] = uuid_fk("app_user.id", nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())

    items: Mapped[list["OrderItem"]] = relationship(back_populates="order", cascade="all, delete-orphan")
    invoice: Mapped["MvpInvoice | None"] = relationship(back_populates="order")


class OrderItem(Base):
    __tablename__ = "order_item"

    id: Mapped[uuid.UUID] = uuid_pk()
    order_id: Mapped[uuid.UUID] = uuid_fk("orders.id")
    product_id: Mapped[uuid.UUID | None] = uuid_fk("product.id", nullable=True)
    name: Mapped[str] = mapped_column(Text)
    qty_ordered: Mapped[Decimal] = mapped_column(Numeric(12, 3))
    price: Mapped[Decimal] = mapped_column(Numeric(12, 2))

    order: Mapped[Order] = relationship(back_populates="items")


class MvpInvoice(Base):
    __tablename__ = "invoice"

    id: Mapped[uuid.UUID] = uuid_pk()
    order_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("orders.id"), unique=True)
    supplier_name: Mapped[str] = mapped_column(Text)
    invoice_number: Mapped[str] = mapped_column(Text, index=True)
    invoice_date: Mapped[date] = mapped_column(Date)
    total_sum: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=Decimal("0"))
    source_file_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    telegram_file_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    ocr_status: Mapped[str] = mapped_column(String(32), default="pending")
    raw_ocr_json: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    order: Mapped[Order] = relationship(back_populates="invoice")
    items: Mapped[list["MvpInvoiceItem"]] = relationship(back_populates="invoice", cascade="all, delete-orphan")
    acceptances: Mapped[list["MvpAcceptance"]] = relationship(back_populates="invoice")


class MvpInvoiceItem(Base):
    __tablename__ = "invoice_item"

    id: Mapped[uuid.UUID] = uuid_pk()
    invoice_id: Mapped[uuid.UUID] = uuid_fk("invoice.id")
    product_id: Mapped[uuid.UUID | None] = uuid_fk("product.id", nullable=True)
    name: Mapped[str] = mapped_column(Text)
    barcode: Mapped[str | None] = mapped_column(Text, nullable=True)
    qty: Mapped[Decimal] = mapped_column(Numeric(12, 3))
    unit: Mapped[str] = mapped_column(String(16), default="шт")
    price: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    line_total: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=Decimal("0"))
    confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    was_edited: Mapped[bool] = mapped_column(Boolean, default=False)

    invoice: Mapped[MvpInvoice] = relationship(back_populates="items")


class MvpAcceptance(Base):
    __tablename__ = "acceptance"

    id: Mapped[uuid.UUID] = uuid_pk()
    order_id: Mapped[uuid.UUID] = uuid_fk("orders.id")
    invoice_id: Mapped[uuid.UUID] = uuid_fk("invoice.id")
    status: Mapped[str] = mapped_column(String(32), default="in_progress")
    accepted_by: Mapped[uuid.UUID | None] = uuid_fk("app_user.id", nullable=True)
    accepted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    invoice: Mapped[MvpInvoice] = relationship(back_populates="acceptances")
    discrepancies: Mapped[list["MvpDiscrepancy"]] = relationship(back_populates="acceptance", cascade="all, delete-orphan")
    act: Mapped["MvpDiscrepancyAct | None"] = relationship(back_populates="acceptance")
    item_checks: Mapped[list["MvpAcceptanceItemCheck"]] = relationship(back_populates="acceptance", cascade="all, delete-orphan")


class MvpAcceptanceItemCheck(Base):
    __tablename__ = "acceptance_item_check"

    id: Mapped[uuid.UUID] = uuid_pk()
    acceptance_id: Mapped[uuid.UUID] = uuid_fk("acceptance.id")
    invoice_item_id: Mapped[uuid.UUID] = uuid_fk("invoice_item.id")
    status: Mapped[str] = mapped_column(String(32), default="not_checked")
    qty_actual: Mapped[Decimal | None] = mapped_column(Numeric(12, 3), nullable=True)
    comment: Mapped[str | None] = mapped_column(Text, nullable=True)
    telegram_photo_file_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    acceptance: Mapped[MvpAcceptance] = relationship(back_populates="item_checks")


class MvpDiscrepancy(Base):
    __tablename__ = "discrepancy"

    id: Mapped[uuid.UUID] = uuid_pk()
    acceptance_id: Mapped[uuid.UUID] = uuid_fk("acceptance.id")
    invoice_item_id: Mapped[uuid.UUID | None] = uuid_fk("invoice_item.id", nullable=True)
    product_id: Mapped[uuid.UUID | None] = uuid_fk("product.id", nullable=True)
    type: Mapped[str] = mapped_column(String(32))
    qty_expected: Mapped[Decimal] = mapped_column(Numeric(12, 3), default=Decimal("0"))
    qty_actual: Mapped[Decimal | None] = mapped_column(Numeric(12, 3), nullable=True)
    qty_defect: Mapped[Decimal | None] = mapped_column(Numeric(12, 3), nullable=True)
    price: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=Decimal("0"))
    amount_delta: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=Decimal("0"))
    photo_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    telegram_photo_file_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    comment: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    acceptance: Mapped[MvpAcceptance] = relationship(back_populates="discrepancies")


class MvpDiscrepancyAct(Base):
    __tablename__ = "discrepancy_act"

    id: Mapped[uuid.UUID] = uuid_pk()
    acceptance_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("acceptance.id"), unique=True)
    number: Mapped[str] = mapped_column(Text)
    original_sum: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=Decimal("0"))
    corrected_sum: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=Decimal("0"))
    total_delta: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=Decimal("0"))
    status: Mapped[str] = mapped_column(String(32), default="created")
    supplier_comment: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    acceptance: Mapped[MvpAcceptance] = relationship(back_populates="act")


class AgentConversation(Base):
    __tablename__ = "agent_conversation"

    id: Mapped[uuid.UUID] = uuid_pk()
    user_id: Mapped[uuid.UUID | None] = uuid_fk("app_user.id", nullable=True)
    title: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    messages: Mapped[list["AgentMessage"]] = relationship(back_populates="conversation", cascade="all, delete-orphan")


class AgentMessage(Base):
    __tablename__ = "agent_message"

    id: Mapped[uuid.UUID] = uuid_pk()
    conversation_id: Mapped[uuid.UUID] = uuid_fk("agent_conversation.id")
    role: Mapped[str] = mapped_column(String(32))
    content: Mapped[str] = mapped_column(Text)
    tool_calls: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    conversation: Mapped[AgentConversation] = relationship(back_populates="messages")
