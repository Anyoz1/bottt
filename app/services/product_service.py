from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.db.models import Product, StockItem


async def find_by_barcode(session: AsyncSession, barcode: str) -> Product | None:
    return await session.scalar(select(Product).where(Product.barcode == barcode))


async def create_product(
    session: AsyncSession,
    name: str,
    barcode: str | None = None,
    sku: str | None = None,
    image_file_id: str | None = None,
    category: str | None = None,
) -> Product:
    product = Product(name=name, barcode=barcode, sku=sku, image_file_id=image_file_id, category=category)
    session.add(product)
    await session.commit()
    await session.refresh(product)
    return product


async def create_unknown_from_photo(session: AsyncSession, image_file_id: str) -> Product:
    return await create_product(
        session,
        name=mock_vlm_product_name(image_file_id),
        image_file_id=image_file_id,
        category="Неопознанные",
    )


def mock_vlm_product_name(_: str) -> str:
    return "Coca-Cola 1L"


async def list_stock(session: AsyncSession) -> list[StockItem]:
    return list(await session.scalars(select(StockItem).options(selectinload(StockItem.product)).order_by(StockItem.id.desc())))


async def upsert_stock(session: AsyncSession, product_id: int, company_id: int | None, quantity: Decimal) -> StockItem:
    stock = await session.scalar(select(StockItem).where(StockItem.product_id == product_id, StockItem.company_id == company_id))
    if stock:
        stock.quantity += quantity
    else:
        stock = StockItem(product_id=product_id, company_id=company_id, quantity=quantity)
        session.add(stock)
    await session.commit()
    await session.refresh(stock)
    return stock
