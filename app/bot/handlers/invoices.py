from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import Message

from app.db.session import async_session_maker
from app.services.product_service import create_product, create_unknown_from_photo, find_by_barcode

router = Router()


class ProductSearch(StatesGroup):
    barcode = State()
    add_name = State()


@router.message(F.text == "Поиск товара")
async def product_search_start(message: Message, state: FSMContext) -> None:
    await state.set_state(ProductSearch.barcode)
    await message.answer("Введите штрихкод товара или отправьте фото товара без штрихкода:")


@router.message(ProductSearch.barcode, F.photo)
async def product_photo(message: Message, state: FSMContext) -> None:
    async with async_session_maker() as session:
        product = await create_unknown_from_photo(session, message.photo[-1].file_id)
    await state.clear()
    await message.answer(
        "Фото сохранено. Mock VLM распознал и создал товар:\n"
        f"#{product.id} {product.name}\nКатегория: {product.category}"
    )


@router.message(ProductSearch.barcode)
async def product_barcode(message: Message, state: FSMContext) -> None:
    barcode = message.text.strip()
    async with async_session_maker() as session:
        product = await find_by_barcode(session, barcode)
    if product:
        await state.clear()
        await message.answer(f"Товар найден:\n#{product.id} {product.name}\nSKU: {product.sku or '-'}\nКатегория: {product.category or '-'}")
        return
    await state.update_data(barcode=barcode)
    await state.set_state(ProductSearch.add_name)
    await message.answer("Штрихкод не найден. Введите название товара, чтобы добавить его, или '-' для отмены:")


@router.message(ProductSearch.add_name)
async def product_add_name(message: Message, state: FSMContext) -> None:
    if message.text.strip() == "-":
        await state.clear()
        await message.answer("Добавление отменено.")
        return
    data = await state.get_data()
    async with async_session_maker() as session:
        product = await create_product(session, message.text.strip(), barcode=data["barcode"])
    await state.clear()
    await message.answer(f"Товар добавлен:\n#{product.id} {product.name}\nШтрихкод: {product.barcode}")
