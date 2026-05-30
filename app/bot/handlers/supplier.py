from datetime import datetime

from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, Message

from app.bot.keyboards import act_list_keyboard, invoice_list_keyboard, ship_keyboard, supplier_act_keyboard
from app.db.session import async_session_maker
from app.enums import InvoiceStatus
from app.services.discrepancy_service import approve_act, format_act, get_act, list_acts, reject_act
from app.services.invoice_service import create_invoice, format_invoice, get_or_create_user, list_user_invoices, ship_invoice

router = Router()


class CreateInvoice(StatesGroup):
    client_name = State()
    number = State()
    date = State()
    item_name = State()
    item_barcode = State()
    item_quantity = State()
    item_price = State()
    add_more = State()


class RejectAct(StatesGroup):
    comment = State()


@router.message(F.text.in_({"Создать накладную", "🧾 Создать накладную"}))
async def create_invoice_start(message: Message, state: FSMContext) -> None:
    await state.clear()
    await state.set_state(CreateInvoice.client_name)
    await message.answer("🧾 Создание накладной\nВведите название магазина:")


@router.message(CreateInvoice.client_name)
async def create_invoice_client(message: Message, state: FSMContext) -> None:
    await state.update_data(client_name=message.text.strip(), items=[])
    await state.set_state(CreateInvoice.number)
    await message.answer("Введите номер накладной:")


@router.message(CreateInvoice.number)
async def create_invoice_number(message: Message, state: FSMContext) -> None:
    await state.update_data(invoice_number=message.text.strip())
    await state.set_state(CreateInvoice.date)
    await message.answer("Введите дату накладной в формате ДД.ММ.ГГГГ:")


@router.message(CreateInvoice.date)
async def create_invoice_date(message: Message, state: FSMContext) -> None:
    try:
        invoice_date = datetime.strptime(message.text.strip(), "%d.%m.%Y").date()
    except ValueError:
        await message.answer("Дата не распознана. Используйте формат ДД.ММ.ГГГГ.")
        return
    await state.update_data(invoice_date=invoice_date.isoformat())
    await state.set_state(CreateInvoice.item_name)
    await message.answer("Введите название товара:")


@router.message(CreateInvoice.item_name)
async def item_name(message: Message, state: FSMContext) -> None:
    await state.update_data(current_item={"name": message.text.strip()})
    await state.set_state(CreateInvoice.item_barcode)
    await message.answer("Введите штрихкод или '-' чтобы пропустить:")


@router.message(CreateInvoice.item_barcode)
async def item_barcode(message: Message, state: FSMContext) -> None:
    data = await state.get_data()
    current = data["current_item"]
    barcode = message.text.strip()
    current["barcode"] = None if barcode == "-" else barcode
    await state.update_data(current_item=current)
    await state.set_state(CreateInvoice.item_quantity)
    await message.answer("Введите количество:")


@router.message(CreateInvoice.item_quantity)
async def item_quantity(message: Message, state: FSMContext) -> None:
    await state.update_data(item_quantity=message.text.strip())
    await state.set_state(CreateInvoice.item_price)
    await message.answer("Введите цену за единицу:")


@router.message(CreateInvoice.item_price)
async def item_price(message: Message, state: FSMContext) -> None:
    data = await state.get_data()
    current = data["current_item"]
    current["quantity"] = data["item_quantity"]
    current["price"] = message.text.strip()
    items = data["items"]
    items.append(current)
    await state.update_data(items=items, current_item=None)
    await state.set_state(CreateInvoice.add_more)
    await message.answer("Товар добавлен. Добавить ещё? Напишите 'да' или 'нет'.")


@router.message(CreateInvoice.add_more)
async def add_more(message: Message, state: FSMContext) -> None:
    if message.text.lower().strip() in {"да", "yes", "y"}:
        await state.set_state(CreateInvoice.item_name)
        await message.answer("Введите название товара:")
        return

    data = await state.get_data()
    async with async_session_maker() as session:
        user = await get_or_create_user(session, message.from_user.id, message.from_user.username, message.from_user.full_name)
        invoice = await create_invoice(
            session,
            user,
            data["client_name"],
            data["invoice_number"],
            datetime.fromisoformat(data["invoice_date"]).date(),
            data["items"],
            InvoiceStatus.INVOICE_CREATED,
        )
    await state.clear()
    await message.answer("✅ Накладная создана:\n\n" + format_invoice(invoice))


@router.message(F.text == "Мои накладные")
async def my_invoices(message: Message) -> None:
    async with async_session_maker() as session:
        user = await get_or_create_user(session, message.from_user.id, message.from_user.username, message.from_user.full_name)
        invoices = await list_user_invoices(session, user)
    await message.answer("Мои накладные:", reply_markup=invoice_list_keyboard(invoices, "invoice"))


@router.message(F.text == "Отгрузить накладную")
async def ship_menu(message: Message) -> None:
    async with async_session_maker() as session:
        user = await get_or_create_user(session, message.from_user.id, message.from_user.username, message.from_user.full_name)
        invoices = [i for i in await list_user_invoices(session, user) if i.status == InvoiceStatus.INVOICE_CREATED]
    await message.answer("Выберите накладную для отгрузки:", reply_markup=ship_keyboard(invoices))


@router.callback_query(F.data.startswith("ship:"))
async def do_ship(callback: CallbackQuery) -> None:
    invoice_id = int(callback.data.split(":")[1])
    async with async_session_maker() as session:
        invoice = await ship_invoice(session, invoice_id)
    await callback.message.answer(f"Накладная #{invoice.id} отгружена. Статус: {invoice.status.value}")
    await callback.answer()


@router.callback_query(F.data.startswith("invoice:"))
async def show_invoice(callback: CallbackQuery) -> None:
    from app.services.invoice_service import get_invoice

    invoice_id = int(callback.data.split(":")[1])
    async with async_session_maker() as session:
        invoice = await get_invoice(session, invoice_id)
    await callback.message.answer(format_invoice(invoice))
    await callback.answer()


@router.message(F.text.in_({"Акты расхождений", "Мои акты расхождений"}))
async def acts(message: Message) -> None:
    async with async_session_maker() as session:
        acts_ = await list_acts(session)
    await message.answer("Акты расхождений:", reply_markup=act_list_keyboard(acts_))


@router.callback_query(F.data.startswith("act:"))
async def show_act(callback: CallbackQuery, state: FSMContext) -> None:
    act_id = int(callback.data.split(":")[1])
    async with async_session_maker() as session:
        act = await get_act(session, act_id)
    await state.update_data(reject_act_id=act_id)
    await callback.message.answer(format_act(act), reply_markup=supplier_act_keyboard(act_id))
    await callback.answer()


@router.callback_query(F.data.startswith("act_approve:"))
async def approve(callback: CallbackQuery) -> None:
    act_id = int(callback.data.split(":")[1])
    async with async_session_maker() as session:
        await approve_act(session, act_id)
    await callback.message.answer("Акт принят.")
    await callback.answer()


@router.callback_query(F.data.startswith("act_reject:"))
async def reject(callback: CallbackQuery, state: FSMContext) -> None:
    await state.update_data(reject_act_id=int(callback.data.split(":")[1]))
    await state.set_state(RejectAct.comment)
    await callback.message.answer("Введите комментарий отклонения:")
    await callback.answer()


@router.message(RejectAct.comment)
async def reject_comment(message: Message, state: FSMContext) -> None:
    data = await state.get_data()
    async with async_session_maker() as session:
        await reject_act(session, data["reject_act_id"], message.text.strip())
    await state.clear()
    await message.answer("Акт отклонён.")
