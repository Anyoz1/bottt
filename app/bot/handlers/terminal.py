import re
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from uuid import UUID

from aiogram import F, Router
from aiogram.filters import Command, StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, KeyboardButton, Message, ReplyKeyboardMarkup
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.db.models import (
    AppUser,
    MvpAcceptance,
    MvpAcceptanceItemCheck,
    MvpDiscrepancy,
    MvpDiscrepancyAct,
    MvpInvoice,
    MvpInvoiceItem,
    MvpProduct,
    Order,
    OrderItem,
    Organization,
)
from app.db.seed_demo import STORE_NAME, SUPPLIER_NAME, seed_demo_data
from app.db.session import async_session_maker
from app.services.agent_service import answer_agent_question
from app.services.user_context_service import (
    bind_user_to_organization,
    get_current_user,
    get_user_role_context,
    reset_user_role,
)

router = Router()


class TerminalState(StatesGroup):
    choosing_store = State()
    ocr_edit_value = State()
    ocr_add_name = State()
    ocr_add_qty = State()
    ocr_add_price = State()
    ai_text = State()
    shortage_qty = State()
    surplus_qty = State()
    misgrade_name = State()
    misgrade_qty = State()
    defect_qty = State()
    defect_photo = State()
    defect_comment = State()
    item_comment = State()
    find_product = State()
    reject_comment = State()
    supplier_comment = State()
    agent_question = State()


def start_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="🏪 Я сотрудник магазина", callback_data="t_store")],
            [InlineKeyboardButton(text="🚚 Я поставщик", callback_data="t_supplier")],
            [InlineKeyboardButton(text="ℹ️ Помощь", callback_data="t_help")],
        ]
    )


def store_menu() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text="📸 Снять/загрузить накладную")],
            [KeyboardButton(text="📦 Мои накладные"), KeyboardButton(text="✅ Приёмка товара")],
            [KeyboardButton(text="⚠️ Мои расхождения"), KeyboardButton(text="📄 Акты моего магазина")],
            [KeyboardButton(text="🤖 Помощник"), KeyboardButton(text="ℹ️ Помощь")],
            [KeyboardButton(text="⬅️ Главное меню")],
        ],
        resize_keyboard=True,
    )


def supplier_menu() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text="📦 Мои отгрузки"), KeyboardButton(text="⚠️ Входящие акты")],
            [KeyboardButton(text="✅ Принятые акты"), KeyboardButton(text="❌ Отклонённые акты")],
            [KeyboardButton(text="🤖 Помощник"), KeyboardButton(text="ℹ️ Помощь")],
            [KeyboardButton(text="⬅️ Главное меню")],
        ],
        resize_keyboard=True,
    )


def back_menu(cb: str = "t_store_menu") -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="⬅️ Назад", callback_data=cb)],
            [InlineKeyboardButton(text="🏠 Главное меню", callback_data="t_main")],
        ]
    )


def _store_home_text(org: Organization) -> str:
    return (
        "🏪 Терминал магазина\n"
        "Вы работаете как сотрудник:\n"
        f"{org.name}\n\n"
        "Что нужно сделать?"
    )


def _supplier_home_text(org: Organization) -> str:
    return (
        "🚚 Кабинет поставщика\n"
        "Вы работаете как:\n"
        f"{org.name}"
    )


@router.message(Command("start"))
async def start(message: Message, state: FSMContext) -> None:
    await state.clear()
    async with async_session_maker() as session:
        user, org = await get_user_role_context(session, message.from_user.id)
    if user and org and user.role == "store":
        await state.update_data(store_org_id=str(org.id), app_user_id=str(user.id))
        await message.answer(_store_home_text(org), reply_markup=store_menu())
    elif user and org and user.role == "distributor":
        await state.update_data(supplier_org_id=str(org.id), app_user_id=str(user.id))
        await message.answer(_supplier_home_text(org), reply_markup=supplier_menu())
    else:
        await message.answer("Smart Acceptance — терминал приёмки накладных.\nВыберите роль для входа:", reply_markup=start_keyboard())


@router.callback_query(F.data == "t_main")
async def start_cb(callback: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    async with async_session_maker() as session:
        user, org = await get_user_role_context(session, callback.from_user.id)
    if user and org and user.role == "store":
        await state.update_data(store_org_id=str(org.id), app_user_id=str(user.id))
        await callback.message.answer(_store_home_text(org), reply_markup=store_menu())
    elif user and org and user.role == "distributor":
        await state.update_data(supplier_org_id=str(org.id), app_user_id=str(user.id))
        await callback.message.answer(_supplier_home_text(org), reply_markup=supplier_menu())
    else:
        await callback.message.answer("Smart Acceptance — терминал приёмки накладных.\nВыберите роль для входа:", reply_markup=start_keyboard())
    await callback.answer()


@router.message(Command("help"))
@router.message(F.text == "ℹ️ Помощь")
@router.callback_query(F.data == "t_help")
async def help_handler(event: Message | CallbackQuery) -> None:
    from_user = event.from_user
    async with async_session_maker() as session:
        user, _ = await get_user_role_context(session, from_user.id)
    if user and user.role == "distributor":
        text = "ℹ️ Помощь поставщика\n\n1. Откройте входящие акты\n2. Проверьте расхождения\n3. Посмотрите фото брака\n4. Примите или отклоните акт"
    elif user and user.role == "store":
        text = (
            "ℹ️ Помощь магазина\n\n"
            "1. Снимите или загрузите накладную\n"
            "2. Проверьте распознанные товары\n"
            "3. Подтвердите или исправьте данные\n"
            "4. Начните приёмку\n"
            "5. Зафиксируйте недостачу, брак, пересорт или излишек\n"
            "6. Сформируйте акт и отправьте поставщику"
        )
    else:
        text = "ℹ️ Помощь\n\nВыберите роль через /start: сотрудник магазина или поставщик."
    if isinstance(event, CallbackQuery):
        await event.message.answer(text, reply_markup=back_menu("t_main"))
        await event.answer()
    else:
        await event.answer(text, reply_markup=back_menu("t_main"))


@router.message(Command("demo"))
@router.callback_query(F.data == "t_demo")
async def demo(event: Message | CallbackQuery) -> None:
    async with async_session_maker() as session:
        await seed_demo_data(session)
    text = "Демо-данные готовы."
    if isinstance(event, CallbackQuery):
        await event.message.answer(text)
        await event.answer()
    else:
        await event.answer(text)


@router.message(Command("store"))
@router.callback_query(F.data == "t_store")
async def choose_store(event: Message | CallbackQuery, state: FSMContext) -> None:
    async with async_session_maker() as session:
        user, org = await get_user_role_context(session, event.from_user.id)
    if user and org and user.role == "store":
        await state.update_data(store_org_id=str(org.id), app_user_id=str(user.id))
        target = event.message if isinstance(event, CallbackQuery) else event
        await target.answer(_store_home_text(org), reply_markup=store_menu())
        if isinstance(event, CallbackQuery):
            await event.answer()
        return
    if user and org and user.role == "distributor":
        target = event.message if isinstance(event, CallbackQuery) else event
        await target.answer("Вы уже вошли как поставщик. Для смены роли используйте /reset_role.", reply_markup=supplier_menu())
        if isinstance(event, CallbackQuery):
            await event.answer()
        return
    async with async_session_maker() as session:
        stores = list(await session.scalars(select(Organization).where(Organization.org_type == "store").order_by(Organization.name)))
    target = event.message if isinstance(event, CallbackQuery) else event
    if not stores:
        await target.answer("Магазинов пока нет. Нажмите /demo, чтобы создать тестовую базу.", reply_markup=back_menu("t_main"))
    else:
        rows = [[InlineKeyboardButton(text=store.name, callback_data=f"t_choose_store:{store.id}")] for store in stores]
        rows.append([InlineKeyboardButton(text="🏠 Главное меню", callback_data="t_main")])
        await target.answer("🏪 Выберите магазин:", reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))
        await state.set_state(TerminalState.choosing_store)
    if isinstance(event, CallbackQuery):
        await event.answer()


@router.callback_query(F.data.startswith("t_choose_store:"))
async def store_selected(callback: CallbackQuery, state: FSMContext) -> None:
    store_id = UUID(callback.data.split(":")[1])
    async with async_session_maker() as session:
        existing_user, existing_org = await get_user_role_context(session, callback.from_user.id)
        if existing_user and existing_org and existing_user.role == "distributor":
            await callback.message.answer("Вы уже вошли как поставщик. Для смены роли используйте /reset_role.", reply_markup=supplier_menu())
            await callback.answer()
            return
        store = await session.get(Organization, store_id)
        user = await bind_user_to_organization(session, callback.from_user.id, callback.from_user.full_name, store_id, "store")
        await session.commit()
    await state.update_data(store_org_id=str(store_id), app_user_id=str(user.id))
    await state.set_state(None)
    await callback.message.answer(f"Вы работаете как сотрудник магазина: {store.name}", reply_markup=store_menu())
    await callback.answer()


@router.callback_query(F.data == "t_store_menu")
async def store_menu_cb(callback: CallbackQuery, state: FSMContext) -> None:
    store = await _ensure_store_context(callback.message, state, callback.from_user.id, callback.from_user.full_name)
    if store:
        await callback.message.answer(f"🏪 Терминал магазина: {store.name}", reply_markup=store_menu())
    await callback.answer()


@router.message(F.text == "⬅️ Главное меню")
async def main_menu(message: Message, state: FSMContext) -> None:
    await start(message, state)


@router.message(Command("invoices"))
@router.message(F.text == "📦 Мои накладные")
async def store_invoices(message: Message, state: FSMContext) -> None:
    store = await _ensure_store_context(message, state, message.from_user.id, message.from_user.full_name)
    if not store:
        return
    async with async_session_maker() as session:
        invoices = await _store_invoices(session, store.id)
    if not invoices:
        await message.answer("Пока накладных нет. Нажмите /demo, чтобы создать тестовую накладную.", reply_markup=back_menu())
        return
    for invoice in invoices:
        await message.answer(_invoice_summary(invoice), reply_markup=_invoice_buttons(invoice.id))


@router.callback_query(F.data.startswith("t_invoice:"))
async def open_invoice(callback: CallbackQuery) -> None:
    invoice_id = UUID(callback.data.split(":")[1])
    async with async_session_maker() as session:
        invoice = await _load_invoice(session, invoice_id)
        text = await _invoice_card(session, invoice)
    await callback.message.answer(text, reply_markup=_invoice_card_buttons(invoice.id))
    await callback.answer()


@router.message(F.text == "📸 Снять/загрузить накладную")
async def upload_invoice_prompt(message: Message, state: FSMContext) -> None:
    if not await _ensure_store_context(message, state, message.from_user.id, message.from_user.full_name):
        return
    await message.answer(
        "📸 Сфотографируйте бумажную накладную или отправьте PDF. "
        "Я распознаю поставщика, номер, дату, товары, количество, цену и итог.",
        reply_markup=back_menu(),
    )


@router.message(StateFilter(None), F.photo | F.document)
async def upload_invoice_file(message: Message, state: FSMContext) -> None:
    store = await _ensure_store_context(message, state, message.from_user.id, message.from_user.full_name)
    if not store:
        return
    file_id = message.photo[-1].file_id if message.photo else message.document.file_id
    payload = _mock_vlm_payload()
    await state.update_data(ocr_payload=payload, telegram_file_id=file_id, source="ocr")
    await message.answer("Я распознал накладную. Проверьте данные перед сохранением.\n\n" + _payload_preview(payload), reply_markup=_ocr_preview_buttons())


@router.message(Command("ai_invoice"))
@router.message(F.text == "🤖 Заполнить накладную текстом")
async def ai_invoice_start(message: Message, state: FSMContext) -> None:
    if not await _ensure_store_context(message, state, message.from_user.id, message.from_user.full_name):
        return
    await state.set_state(TerminalState.ai_text)
    await message.answer(
        "🤖 Опишите накладную текстом.\n\n"
        "Пример: Поставщик FreshFood, магазин Береке, накладная 123 от 30 мая. "
        "Молоко 20 штук по 450, хлеб 30 штук по 180, кола 24 штуки по 600.",
        reply_markup=back_menu(),
    )


@router.message(TerminalState.ai_text)
async def ai_invoice_parse(message: Message, state: FSMContext) -> None:
    payload = _parse_invoice_text(message.text)
    await state.update_data(ocr_payload=payload, telegram_file_id=None, source="text")
    await state.set_state(None)
    await message.answer(_payload_preview(payload), reply_markup=_ocr_preview_buttons())


@router.callback_query(F.data == "t_ocr_save")
async def ocr_save(callback: CallbackQuery, state: FSMContext) -> None:
    data = await state.get_data()
    payload = data.get("ocr_payload")
    if not payload:
        await callback.message.answer("Черновик не найден. Загрузите накладную ещё раз.", reply_markup=back_menu())
        await callback.answer()
        return
    async with async_session_maker() as session:
        store_id = UUID(data["store_org_id"])
        user_id = UUID(data["app_user_id"])
        invoice = await _create_invoice_from_payload(session, store_id, user_id, payload, data.get("telegram_file_id"))
    await state.update_data(ocr_payload=None, telegram_file_id=None)
    await callback.message.answer(f"✅ Накладная {invoice.invoice_number} сохранена. Теперь можно начать приёмку.", reply_markup=_invoice_buttons(invoice.id))
    await callback.answer()


@router.callback_query(F.data == "t_ocr_edit")
async def ocr_edit(callback: CallbackQuery) -> None:
    await callback.message.answer("Что исправить?", reply_markup=_ocr_edit_buttons())
    await callback.answer()


@router.callback_query(F.data.startswith("t_ocr_field:"))
async def ocr_edit_field(callback: CallbackQuery, state: FSMContext) -> None:
    await state.update_data(edit_target=callback.data.split(":")[1])
    await state.set_state(TerminalState.ocr_edit_value)
    await callback.message.answer("Введите новое значение:")
    await callback.answer()


@router.callback_query(F.data.startswith("t_ocr_item:"))
async def ocr_edit_item(callback: CallbackQuery, state: FSMContext) -> None:
    _, idx, field = callback.data.split(":")
    await state.update_data(edit_target=f"items.{idx}.{field}")
    await state.set_state(TerminalState.ocr_edit_value)
    await callback.message.answer("Введите новое значение:")
    await callback.answer()


@router.message(TerminalState.ocr_edit_value)
async def ocr_edit_value(message: Message, state: FSMContext) -> None:
    data = await state.get_data()
    payload = data["ocr_payload"]
    target = data["edit_target"]
    if target.startswith("items."):
        _, idx, field = target.split(".")
        payload["items"][int(idx)][field] = message.text.strip()
        payload["items"][int(idx)]["was_edited"] = True
    else:
        payload[target] = message.text.strip()
    await state.update_data(ocr_payload=payload)
    await state.set_state(None)
    await message.answer("✅ Изменение сохранено.\n\n" + _payload_preview(payload), reply_markup=_ocr_preview_buttons())


@router.callback_query(F.data == "t_ocr_add")
async def ocr_add(callback: CallbackQuery, state: FSMContext) -> None:
    await state.set_state(TerminalState.ocr_add_name)
    await callback.message.answer("Введите название товара:")
    await callback.answer()


@router.message(TerminalState.ocr_add_name)
async def ocr_add_name(message: Message, state: FSMContext) -> None:
    await state.update_data(new_item={"name": message.text.strip(), "barcode": "", "confidence": 0.8, "was_edited": True})
    await state.set_state(TerminalState.ocr_add_qty)
    await message.answer("Введите количество:")


@router.message(TerminalState.ocr_add_qty)
async def ocr_add_qty(message: Message, state: FSMContext) -> None:
    if not _is_number(message.text):
        await message.answer("Введите число.")
        return
    data = await state.get_data()
    item = data["new_item"]
    item["qty"] = message.text.strip()
    await state.update_data(new_item=item)
    await state.set_state(TerminalState.ocr_add_price)
    await message.answer("Введите цену:")


@router.message(TerminalState.ocr_add_price)
async def ocr_add_price(message: Message, state: FSMContext) -> None:
    if not _is_number(message.text):
        await message.answer("Введите число.")
        return
    data = await state.get_data()
    item = data["new_item"]
    item["price"] = message.text.strip()
    payload = data["ocr_payload"]
    payload["items"].append(item)
    await state.update_data(ocr_payload=payload, new_item=None)
    await state.set_state(None)
    await message.answer("✅ Товар добавлен.\n\n" + _payload_preview(payload), reply_markup=_ocr_preview_buttons())


@router.callback_query(F.data == "t_ocr_delete")
async def ocr_delete_menu(callback: CallbackQuery, state: FSMContext) -> None:
    payload = (await state.get_data()).get("ocr_payload", {"items": []})
    rows = [[InlineKeyboardButton(text=item["name"], callback_data=f"t_ocr_delete_item:{idx}")] for idx, item in enumerate(payload["items"])]
    rows.append([InlineKeyboardButton(text="⬅️ Назад", callback_data="t_ocr_back")])
    await callback.message.answer("Какой товар удалить?", reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))
    await callback.answer()


@router.callback_query(F.data.startswith("t_ocr_delete_item:"))
async def ocr_delete_item(callback: CallbackQuery, state: FSMContext) -> None:
    idx = int(callback.data.split(":")[1])
    data = await state.get_data()
    payload = data["ocr_payload"]
    if 0 <= idx < len(payload["items"]):
        payload["items"].pop(idx)
    await state.update_data(ocr_payload=payload)
    await callback.message.answer("🗑 Товар удалён.\n\n" + _payload_preview(payload), reply_markup=_ocr_preview_buttons())
    await callback.answer()


@router.callback_query(F.data == "t_ocr_back")
async def ocr_back(callback: CallbackQuery, state: FSMContext) -> None:
    payload = (await state.get_data()).get("ocr_payload")
    await callback.message.answer(_payload_preview(payload), reply_markup=_ocr_preview_buttons())
    await callback.answer()


@router.callback_query(F.data == "t_ocr_cancel")
async def ocr_cancel(callback: CallbackQuery, state: FSMContext) -> None:
    await state.update_data(ocr_payload=None, telegram_file_id=None)
    await callback.message.answer("❌ Черновик накладной отменён.", reply_markup=back_menu())
    await callback.answer()


@router.message(F.text == "✅ Приёмка товара")
async def begin_receiving_from_menu(message: Message, state: FSMContext) -> None:
    store = await _ensure_store_context(message, state, message.from_user.id, message.from_user.full_name)
    if not store:
        return
    async with async_session_maker() as session:
        invoices = await _receivable_store_invoices(session, store.id)
    if not invoices:
        await message.answer("Пока нет накладных для приёмки по вашему магазину. Нажмите /demo, чтобы создать тестовую накладную.", reply_markup=back_menu())
        return
    invoice = invoices[0]
    await message.answer("✅ Выберите накладную для приёмки:", reply_markup=_invoice_buttons(invoice.id))


@router.callback_query(F.data.startswith("t_receive:"))
async def receive_invoice(callback: CallbackQuery, state: FSMContext) -> None:
    invoice_id = UUID(callback.data.split(":")[1])
    data = await state.get_data()
    async with async_session_maker() as session:
        invoice = await _load_invoice(session, invoice_id)
        user_id = UUID(data["app_user_id"])
        acceptance = await _get_or_create_acceptance(session, invoice, user_id)
        invoice.order.status = "receiving"
        await session.commit()
        text = await _acceptance_text(session, acceptance)
    await callback.message.answer(text, reply_markup=_acceptance_buttons(invoice))
    await callback.answer()


@router.callback_query(F.data.startswith("t_check_item:"))
async def check_item(callback: CallbackQuery, state: FSMContext) -> None:
    item_id = UUID(callback.data.split(":")[1])
    async with async_session_maker() as session:
        item = await _load_invoice_item(session, item_id)
    await state.update_data(current_item_id=str(item_id))
    await callback.message.answer(_item_check_text(item), reply_markup=_item_check_buttons(item.id, item.invoice_id))
    await callback.answer()


@router.callback_query(F.data.startswith("t_item_accept:"))
async def item_accept(callback: CallbackQuery, state: FSMContext) -> None:
    item_id = UUID(callback.data.split(":")[1])
    data = await state.get_data()
    async with async_session_maker() as session:
        item = await _load_invoice_item(session, item_id)
        invoice = await _load_invoice(session, item.invoice_id)
        acceptance = await _get_or_create_acceptance(session, invoice, UUID(data["app_user_id"]))
        await _upsert_check(session, acceptance, item, "accepted", item.qty)
        await _maybe_accept_all(session, acceptance)
        await session.commit()
    await callback.message.answer("✅ Товар отмечен как принятый полностью.", reply_markup=back_menu(f"t_receive:{item.invoice_id}"))
    await callback.answer()


@router.callback_query(F.data.startswith("t_item_shortage:"))
async def shortage_start(callback: CallbackQuery, state: FSMContext) -> None:
    await state.update_data(current_item_id=callback.data.split(":")[1])
    await state.set_state(TerminalState.shortage_qty)
    await callback.message.answer("➖ Сколько фактически пришло?")
    await callback.answer()


@router.message(TerminalState.shortage_qty)
async def shortage_qty(message: Message, state: FSMContext) -> None:
    if not _is_number(message.text):
        await message.answer("Введите число, например 17.")
        return
    actual = _dec(message.text)
    item_id = UUID((await state.get_data())["current_item_id"])
    async with async_session_maker() as session:
        item = await _load_invoice_item(session, item_id)
        diff = item.qty - actual
        delta = -diff * item.price
    await state.update_data(actual_qty=str(actual), amount_delta=str(delta))
    await message.answer(
        f"➖ Недостача:\nОжидали: {_qty(item.qty)}\nФактически: {_qty(actual)}\n"
        f"Разница: {_qty(diff)}\nКорректировка суммы: {_money(delta)} ₸",
        reply_markup=_confirm_buttons("t_shortage_confirm", "t_item_shortage:" + str(item_id)),
    )


@router.callback_query(F.data == "t_shortage_confirm")
async def shortage_confirm(callback: CallbackQuery, state: FSMContext) -> None:
    data = await state.get_data()
    await _save_discrepancy(callback.message, state, "shortage", qty_actual=Decimal(data["actual_qty"]), comment="Недостача")
    await callback.answer()


@router.callback_query(F.data.startswith("t_item_surplus:"))
async def surplus_start(callback: CallbackQuery, state: FSMContext) -> None:
    await state.update_data(current_item_id=callback.data.split(":")[1])
    await state.set_state(TerminalState.surplus_qty)
    await callback.message.answer("➕ Сколько фактически пришло?")
    await callback.answer()


@router.message(TerminalState.surplus_qty)
async def surplus_qty(message: Message, state: FSMContext) -> None:
    if not _is_number(message.text):
        await message.answer("Введите число.")
        return
    actual = _dec(message.text)
    await _save_discrepancy(message, state, "surplus", qty_actual=actual, comment="Излишек")


@router.callback_query(F.data.startswith("t_item_misgrade:"))
async def misgrade_start(callback: CallbackQuery, state: FSMContext) -> None:
    await state.update_data(current_item_id=callback.data.split(":")[1])
    await state.set_state(TerminalState.misgrade_name)
    await callback.message.answer("🔁 Какой товар пришёл вместо ожидаемого?")
    await callback.answer()


@router.message(TerminalState.misgrade_name)
async def misgrade_name(message: Message, state: FSMContext) -> None:
    await state.update_data(misgrade_name=message.text.strip())
    await state.set_state(TerminalState.misgrade_qty)
    await message.answer("Сколько штук пришло?")


@router.message(TerminalState.misgrade_qty)
async def misgrade_qty(message: Message, state: FSMContext) -> None:
    if not _is_number(message.text):
        await message.answer("Введите число.")
        return
    data = await state.get_data()
    await _save_discrepancy(message, state, "misgrade", qty_actual=_dec(message.text), comment=f"Ожидали товар из накладной, пришло {data['misgrade_name']}")


@router.callback_query(F.data.startswith("t_item_defect:"))
async def defect_start(callback: CallbackQuery, state: FSMContext) -> None:
    await state.update_data(current_item_id=callback.data.split(":")[1])
    await state.set_state(TerminalState.defect_qty)
    await callback.message.answer("🧱 Сколько единиц с браком?")
    await callback.answer()


@router.message(TerminalState.defect_qty)
async def defect_qty(message: Message, state: FSMContext) -> None:
    if not _is_number(message.text):
        await message.answer("Введите число.")
        return
    await state.update_data(defect_qty=message.text.strip())
    await state.set_state(TerminalState.defect_photo)
    await message.answer("📸 Прикрепите фото брака.", reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="⏭ Пропустить для демо", callback_data="t_defect_skip_photo")]]))


@router.message(TerminalState.defect_photo, F.photo)
async def defect_photo(message: Message, state: FSMContext) -> None:
    await state.update_data(defect_photo_file_id=message.photo[-1].file_id)
    await state.set_state(TerminalState.defect_comment)
    await message.answer("💬 Добавьте комментарий. Например: упаковка повреждена, товар протёк, истёк срок.", reply_markup=_skip_comment_keyboard())


@router.callback_query(F.data == "t_defect_skip_photo")
async def defect_skip_photo(callback: CallbackQuery, state: FSMContext) -> None:
    await state.update_data(defect_photo_file_id=None)
    await state.set_state(TerminalState.defect_comment)
    await callback.message.answer("💬 Добавьте комментарий к браку.", reply_markup=_skip_comment_keyboard())
    await callback.answer()


@router.callback_query(F.data == "t_skip_comment")
async def defect_skip_comment(callback: CallbackQuery, state: FSMContext) -> None:
    await _save_defect(callback.message, state, "")
    await callback.answer()


@router.message(TerminalState.defect_comment)
async def defect_comment(message: Message, state: FSMContext) -> None:
    await _save_defect(message, state, message.text.strip())


@router.callback_query(F.data.startswith("t_item_find:"))
async def find_product_start(callback: CallbackQuery, state: FSMContext) -> None:
    await state.update_data(find_invoice_id=callback.data.split(":")[1])
    await state.set_state(TerminalState.find_product)
    await callback.message.answer("📸 Отправьте фото товара или введите число/штрихкод/название.")
    await callback.answer()


@router.message(TerminalState.find_product)
async def find_product(message: Message, state: FSMContext) -> None:
    text = (message.text or "").lower()
    target = "Coca-Cola 1L" if message.photo else None
    if not target:
        if "1" == text.strip() or "молоко" in text:
            target = "Молоко 3.2%"
        elif "2" == text.strip() or "хлеб" in text:
            target = "Хлеб пшеничный"
        elif "3" == text.strip() or "cola" in text or "кола" in text:
            target = "Coca-Cola 1L"
    async with async_session_maker() as session:
        invoice = await _load_invoice(session, UUID((await state.get_data())["find_invoice_id"]))
        item = next((i for i in invoice.items if i.name == target), None)
    if not item:
        await message.answer("Не нашёл товар в накладной. Попробуйте ввести 1, 2, 3 или название.")
        return
    await state.set_state(None)
    await message.answer(
        f"Похоже, это товар из накладной:\n{item.name}\nПо накладной: {_qty(item.qty)} шт\nЦена: {_money(item.price)} ₸",
        reply_markup=InlineKeyboardMarkup(
            inline_keyboard=[
                [InlineKeyboardButton(text="✅ Да, это он", callback_data=f"t_check_item:{item.id}")],
                [InlineKeyboardButton(text="🔎 Выбрать другой товар", callback_data=f"t_item_find:{invoice.id}")],
                [InlineKeyboardButton(text="❌ Отмена", callback_data=f"t_receive:{invoice.id}")],
            ]
        ),
    )


@router.callback_query(F.data.startswith("t_item_comment:"))
async def item_comment_start(callback: CallbackQuery, state: FSMContext) -> None:
    await state.update_data(current_item_id=callback.data.split(":")[1])
    await state.set_state(TerminalState.item_comment)
    await callback.message.answer("💬 Введите комментарий к товару:")
    await callback.answer()


@router.message(TerminalState.item_comment)
async def item_comment(message: Message, state: FSMContext) -> None:
    data = await state.get_data()
    async with async_session_maker() as session:
        item = await _load_invoice_item(session, UUID(data["current_item_id"]))
        invoice = await _load_invoice(session, item.invoice_id)
        acceptance = await _get_or_create_acceptance(session, invoice, UUID(data["app_user_id"]))
        await _upsert_check(session, acceptance, item, "comment", None, message.text.strip())
        await session.commit()
    await state.set_state(None)
    await message.answer("✅ Комментарий сохранён.", reply_markup=back_menu(f"t_check_item:{item.id}"))


@router.callback_query(F.data.startswith("t_form_act:"))
async def form_act(callback: CallbackQuery, state: FSMContext) -> None:
    invoice_id = UUID(callback.data.split(":")[1])
    data = await state.get_data()
    async with async_session_maker() as session:
        invoice = await _load_invoice(session, invoice_id)
        acceptance = await _get_or_create_acceptance(session, invoice, UUID(data["app_user_id"]))
        await session.refresh(acceptance, ["discrepancies"])
        if not acceptance.discrepancies:
            await callback.message.answer(
                "Расхождений нет. Можно принять накладную.",
                reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="✅ Принять накладную", callback_data=f"t_accept_invoice:{invoice.id}")]]),
            )
            await callback.answer()
            return
        act = await _create_or_update_act(session, acceptance, invoice)
        await session.commit()
        text = await _act_text(session, act)
    await callback.message.answer(text, reply_markup=_act_store_buttons(act.id))
    await callback.answer()


@router.callback_query(F.data.startswith("t_accept_invoice:"))
async def accept_invoice(callback: CallbackQuery, state: FSMContext) -> None:
    invoice_id = UUID(callback.data.split(":")[1])
    data = await state.get_data()
    async with async_session_maker() as session:
        invoice = await _load_invoice(session, invoice_id)
        acceptance = await _get_or_create_acceptance(session, invoice, UUID(data["app_user_id"]))
        acceptance.status = "accepted"
        acceptance.accepted_at = datetime.now()
        invoice.order.status = "accepted"
        await session.commit()
    await callback.message.answer("✅ Накладная принята без расхождений.", reply_markup=back_menu())
    await callback.answer()


@router.callback_query(F.data.startswith("t_send_act:"))
async def send_act(callback: CallbackQuery) -> None:
    act_id = UUID(callback.data.split(":")[1])
    async with async_session_maker() as session:
        act = await _load_act(session, act_id)
        act.status = "sent"
        act.acceptance.status = "discrepancy"
        invoice = await _load_invoice(session, act.acceptance.invoice_id)
        invoice.order.status = "act_created"
        await session.commit()
    await callback.message.answer("📤 Акт отправлен поставщику. Поставщик увидит его в кабинете.", reply_markup=back_menu())
    await callback.answer()


@router.message(Command("supplier"))
@router.callback_query(F.data == "t_supplier")
async def supplier_cabinet(event: Message | CallbackQuery, state: FSMContext) -> None:
    target = event.message if isinstance(event, CallbackQuery) else event
    async with async_session_maker() as session:
        user, org = await get_user_role_context(session, event.from_user.id)
        if user and org and user.role == "distributor":
            await state.update_data(supplier_org_id=str(org.id), app_user_id=str(user.id))
            await target.answer(_supplier_home_text(org), reply_markup=supplier_menu())
        elif user and org and user.role == "store":
            await state.update_data(store_org_id=str(org.id), app_user_id=str(user.id))
            await target.answer("Вы уже вошли как сотрудник магазина. Для смены роли используйте /reset_role.", reply_markup=store_menu())
        else:
            suppliers = list(await session.scalars(select(Organization).where(Organization.org_type == "distributor").order_by(Organization.name)))
            if not suppliers:
                await target.answer("Поставщиков пока нет. Нажмите /demo, чтобы создать тестовую базу.", reply_markup=back_menu("t_main"))
            else:
                rows = [[InlineKeyboardButton(text=s.name, callback_data=f"t_choose_supplier:{s.id}")] for s in suppliers]
                rows.append([InlineKeyboardButton(text="🏠 Главное меню", callback_data="t_main")])
                await target.answer("🚚 Выберите поставщика:", reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))
    if isinstance(event, CallbackQuery):
        await event.answer()


@router.callback_query(F.data.startswith("t_choose_supplier:"))
async def supplier_selected(callback: CallbackQuery, state: FSMContext) -> None:
    supplier_id = UUID(callback.data.split(":")[1])
    async with async_session_maker() as session:
        existing_user, existing_org = await get_user_role_context(session, callback.from_user.id)
        if existing_user and existing_org and existing_user.role == "store":
            await callback.message.answer("Вы уже вошли как сотрудник магазина. Для смены роли используйте /reset_role.", reply_markup=store_menu())
            await callback.answer()
            return
        supplier = await session.get(Organization, supplier_id)
        user = await bind_user_to_organization(session, callback.from_user.id, callback.from_user.full_name, supplier_id, "distributor")
        await session.commit()
    await state.update_data(supplier_org_id=str(supplier_id), app_user_id=str(user.id))
    await callback.message.answer(_supplier_home_text(supplier), reply_markup=supplier_menu())
    await callback.answer()


@router.message(Command("acts"))
@router.message(F.text == "⚠️ Входящие акты")
async def acts(message: Message) -> None:
    async with async_session_maker() as session:
        user, org = await get_user_role_context(session, message.from_user.id)
        if not user or not org:
            await message.answer("Сначала войдите через /start.", reply_markup=back_menu("t_main"))
            return
        if user.role == "store":
            acts_ = await _store_acts(session, org.id)
        elif user.role == "distributor":
            acts_ = await _supplier_acts(session, org.id)
        else:
            await message.answer("Сначала выберите роль через /start.", reply_markup=back_menu("t_main"))
            return
    if not acts_:
        if user.role == "store":
            await message.answer("Пока актов по вашему магазину нет.", reply_markup=back_menu("t_store_menu"))
        else:
            await message.answer("Пока входящих актов для вашего поставщика нет.", reply_markup=back_menu("t_supplier"))
        return
    for act in acts_:
        markup = _act_store_buttons(act.id) if user.role == "store" else _supplier_act_buttons(act.id)
        await message.answer(_act_summary(act), reply_markup=markup)


@router.message(F.text.in_({"📄 Акты моего магазина", "⚠️ Мои расхождения"}))
async def store_acts(message: Message, state: FSMContext) -> None:
    store = await _ensure_store_context(message, state, message.from_user.id, message.from_user.full_name)
    if not store:
        return
    async with async_session_maker() as session:
        acts_ = await _store_acts(session, store.id)
    if not acts_:
        await message.answer("Пока актов по вашему магазину нет.", reply_markup=back_menu("t_store_menu"))
        return
    for act in acts_:
        await message.answer(_act_summary(act), reply_markup=_act_store_buttons(act.id))


@router.callback_query(F.data.startswith("t_supplier_act:"))
async def supplier_open_act(callback: CallbackQuery) -> None:
    act_id = UUID(callback.data.split(":")[1])
    async with async_session_maker() as session:
        act = await _load_act(session, act_id)
        text = await _act_text(session, act)
    await callback.message.answer(text, reply_markup=_supplier_act_detail_buttons(act.id))
    await callback.answer()


@router.callback_query(F.data.startswith("t_act_photos:"))
async def act_photos(callback: CallbackQuery) -> None:
    act_id = UUID(callback.data.split(":")[1])
    async with async_session_maker() as session:
        act = await _load_act(session, act_id)
        photos = []
        for d in act.acceptance.discrepancies:
            if d.telegram_photo_file_id:
                item = await session.get(MvpInvoiceItem, d.invoice_item_id) if d.invoice_item_id else None
                photos.append((d.telegram_photo_file_id, item.name if item else "-", d.type, d.qty_defect or d.qty_actual or Decimal("0"), d.comment))
    if not photos:
        await callback.message.answer("Фото к этому акту не прикреплены.")
    else:
        for file_id, name, dtype, qty, comment in photos:
            await callback.bot.send_photo(
                callback.message.chat.id,
                file_id,
                caption=f"{name}\n{_dtype_ru(dtype)}\nКоличество: {_qty(qty)}\nКомментарий: {comment or '-'}",
            )
    await callback.answer()


@router.callback_query(F.data.startswith("t_act_accept:"))
async def act_accept(callback: CallbackQuery) -> None:
    act_id = UUID(callback.data.split(":")[1])
    async with async_session_maker() as session:
        act = await _load_act(session, act_id)
        act.status = "accepted_by_supplier"
        invoice = await _load_invoice(session, act.acceptance.invoice_id)
        invoice.order.status = "invoice_corrected"
        await session.commit()
        total_delta = act.total_delta
        corrected = act.corrected_sum
    await callback.message.answer(f"✅ Акт принят. Счёт должен быть скорректирован на {_money(total_delta)} ₸. Итоговая сумма: {_money(corrected)} ₸.")
    await callback.answer()


@router.callback_query(F.data.startswith("t_act_reject:"))
async def act_reject_start(callback: CallbackQuery, state: FSMContext) -> None:
    await state.update_data(act_id=callback.data.split(":")[1])
    await state.set_state(TerminalState.reject_comment)
    await callback.message.answer("❌ Укажите комментарий для отклонения.")
    await callback.answer()


@router.message(TerminalState.reject_comment)
async def act_reject_finish(message: Message, state: FSMContext) -> None:
    data = await state.get_data()
    async with async_session_maker() as session:
        act = await _load_act(session, UUID(data["act_id"]))
        act.status = "rejected_by_supplier"
        act.supplier_comment = message.text.strip()
        invoice = await _load_invoice(session, act.acceptance.invoice_id)
        invoice.order.status = "discrepancy"
        await session.commit()
    await state.set_state(None)
    await message.answer("❌ Акт отклонён. Комментарий сохранён и будет виден магазину.")


@router.callback_query(F.data.startswith("t_act_comment:"))
async def supplier_comment_start(callback: CallbackQuery, state: FSMContext) -> None:
    await state.update_data(act_id=callback.data.split(":")[1])
    await state.set_state(TerminalState.supplier_comment)
    await callback.message.answer("💬 Введите комментарий поставщика:")
    await callback.answer()


@router.message(TerminalState.supplier_comment)
async def supplier_comment_finish(message: Message, state: FSMContext) -> None:
    data = await state.get_data()
    async with async_session_maker() as session:
        act = await _load_act(session, UUID(data["act_id"]))
        act.supplier_comment = message.text.strip()
        await session.commit()
    await state.set_state(None)
    await message.answer("✅ Комментарий поставщика сохранён.")


@router.message(F.text.in_({"✅ Принятые акты", "❌ Отклонённые акты"}))
async def accepted_acts(message: Message) -> None:
    status = "accepted_by_supplier" if message.text.startswith("✅") else "rejected_by_supplier"
    async with async_session_maker() as session:
        user, org = await get_user_role_context(session, message.from_user.id)
        if not user or user.role != "distributor" or not org:
            await message.answer("Этот раздел доступен только поставщику.", reply_markup=back_menu("t_main"))
            return
        acts_ = await _supplier_acts(session, org.id, status)
    if not acts_:
        await message.answer("Пока данных нет.", reply_markup=back_menu("t_supplier"))
        return
    for act in acts_:
        await message.answer(f"🧾 Акт {act.number}\nИтоговая сумма: {_money(act.corrected_sum)} ₸\nСтатус: {act.status}", reply_markup=_supplier_act_buttons(act.id))


@router.message(F.text == "📦 Мои отгрузки")
async def supplier_invoices(message: Message) -> None:
    async with async_session_maker() as session:
        user, supplier = await get_user_role_context(session, message.from_user.id)
        if not user or user.role != "distributor" or not supplier:
            await message.answer("Этот раздел доступен только поставщику.", reply_markup=back_menu("t_main"))
            return
        rows = list(
            await session.scalars(
                select(MvpInvoice).join(Order).where(Order.supplier_org_id == supplier.id).options(selectinload(MvpInvoice.items), selectinload(MvpInvoice.order))
            )
        )
    if not rows:
        await message.answer("Пока накладных нет. Нажмите /demo.", reply_markup=back_menu("t_supplier"))
        return
    for invoice in rows:
        await message.answer(_invoice_summary(invoice), reply_markup=back_menu("t_supplier"))


@router.message(Command("agent"))
@router.message(F.text == "🤖 Помощник")
@router.callback_query(F.data == "t_agent")
async def agent_start(event: Message | CallbackQuery, state: FSMContext) -> None:
    await state.set_state(TerminalState.agent_question)
    text = (
        "🤖 Агент\n"
        "Спросите: какие накладные у магазина, какие акты у поставщика, сколько расхождений, "
        "как принять накладную, как зафиксировать брак, как найти товар по фото, какая сумма после корректировки."
    )
    target = event.message if isinstance(event, CallbackQuery) else event
    await target.answer(text, reply_markup=back_menu("t_main"))
    if isinstance(event, CallbackQuery):
        await event.answer()


@router.message(TerminalState.agent_question)
async def agent_answer(message: Message, state: FSMContext) -> None:
    if message.text.lower().strip() in {"выход", "назад", "стоп"}:
        await state.set_state(None)
        await message.answer("✅ Агент закрыт.", reply_markup=back_menu("t_main"))
        return
    async with async_session_maker() as session:
        user, org = await get_user_role_context(session, message.from_user.id)
        user_context = {
            "role": user.role if user else None,
            "organization_id": str(org.id) if org else None,
            "store_org_id": str(org.id) if user and user.role == "store" and org else None,
            "supplier_org_id": str(org.id) if user and user.role == "distributor" and org else None,
            "app_user_id": str(user.id) if user else None,
        }
        answer = await answer_agent_question(session, message.text, user_context)
    await message.answer(answer)


@router.message(Command("reset_role"))
async def reset_role_start(message: Message) -> None:
    await message.answer(
        "Сбросить текущую роль и организацию?",
        reply_markup=InlineKeyboardMarkup(
            inline_keyboard=[
                [InlineKeyboardButton(text="✅ Да, сбросить", callback_data="t_reset_role_confirm")],
                [InlineKeyboardButton(text="❌ Отмена", callback_data="t_reset_role_cancel")],
            ]
        ),
    )


@router.callback_query(F.data == "t_reset_role_confirm")
async def reset_role_confirm(callback: CallbackQuery, state: FSMContext) -> None:
    async with async_session_maker() as session:
        await reset_user_role(session, callback.from_user.id)
        await session.commit()
    await state.clear()
    await callback.message.answer("✅ Роль сброшена. Нажмите /start, чтобы выбрать роль заново.", reply_markup=start_keyboard())
    await callback.answer()


@router.callback_query(F.data == "t_reset_role_cancel")
async def reset_role_cancel(callback: CallbackQuery) -> None:
    await callback.message.answer("Сброс отменён.")
    await callback.answer()


async def _ensure_store_context(message: Message, state: FSMContext, telegram_id: int, full_name: str) -> Organization | None:
    data = await state.get_data()
    if data.get("store_org_id"):
        async with async_session_maker() as session:
            return await session.get(Organization, UUID(data["store_org_id"]))
    async with async_session_maker() as session:
        user, org = await get_user_role_context(session, telegram_id)
        if not user or user.role != "store" or not org:
            await message.answer("Сначала войдите как сотрудник магазина через /start.", reply_markup=back_menu("t_main"))
            return None
        await state.update_data(store_org_id=str(org.id), app_user_id=str(user.id))
        return org


async def _get_or_create_tg_user(session: AsyncSession, telegram_id: int, full_name: str, org_id, role: str) -> AppUser:
    user = await session.scalar(select(AppUser).where(AppUser.telegram_id == telegram_id))
    if user:
        user.organization_id = org_id
        user.role = role
        user.full_name = full_name or user.full_name
        return user
    user = AppUser(organization_id=org_id, telegram_id=telegram_id, role=role, full_name=full_name or "Telegram user")
    session.add(user)
    await session.flush()
    return user


async def _store_invoices(session: AsyncSession, store_id) -> list[MvpInvoice]:
    return list(
        await session.scalars(
            select(MvpInvoice)
            .join(Order)
            .where(Order.store_org_id == store_id)
            .options(selectinload(MvpInvoice.items), selectinload(MvpInvoice.order))
            .order_by(MvpInvoice.created_at.desc())
        )
    )


async def _receivable_store_invoices(session: AsyncSession, store_id) -> list[MvpInvoice]:
    return list(
        await session.scalars(
            select(MvpInvoice)
            .join(Order)
            .where(Order.store_org_id == store_id, Order.status.in_(("shipped", "receiving", "discrepancy", "act_created")))
            .options(selectinload(MvpInvoice.items), selectinload(MvpInvoice.order))
            .order_by(MvpInvoice.created_at.desc())
        )
    )


async def _load_invoice(session: AsyncSession, invoice_id) -> MvpInvoice:
    invoice = await session.scalar(
        select(MvpInvoice)
        .where(MvpInvoice.id == invoice_id)
        .options(selectinload(MvpInvoice.items), selectinload(MvpInvoice.order))
    )
    if invoice is None:
        raise ValueError("Накладная не найдена")
    return invoice


async def _load_invoice_item(session: AsyncSession, item_id) -> MvpInvoiceItem:
    item = await session.get(MvpInvoiceItem, item_id)
    if item is None:
        raise ValueError("Позиция не найдена")
    return item


async def _get_or_create_acceptance(session: AsyncSession, invoice: MvpInvoice, user_id) -> MvpAcceptance:
    acceptance = await session.scalar(
        select(MvpAcceptance)
        .where(MvpAcceptance.invoice_id == invoice.id)
        .options(selectinload(MvpAcceptance.discrepancies), selectinload(MvpAcceptance.item_checks))
    )
    if acceptance:
        return acceptance
    acceptance = MvpAcceptance(order_id=invoice.order_id, invoice_id=invoice.id, status="in_progress", accepted_by=user_id)
    session.add(acceptance)
    await session.flush()
    return acceptance


async def _upsert_check(session: AsyncSession, acceptance: MvpAcceptance, item: MvpInvoiceItem, status: str, qty_actual: Decimal | None, comment: str | None = None) -> MvpAcceptanceItemCheck:
    row = await session.scalar(select(MvpAcceptanceItemCheck).where(MvpAcceptanceItemCheck.acceptance_id == acceptance.id, MvpAcceptanceItemCheck.invoice_item_id == item.id))
    if row is None:
        row = MvpAcceptanceItemCheck(acceptance_id=acceptance.id, invoice_item_id=item.id)
        session.add(row)
    row.status = status
    row.qty_actual = qty_actual
    row.comment = comment
    return row


async def _save_discrepancy(message: Message, state: FSMContext, dtype: str, qty_actual: Decimal, comment: str) -> None:
    data = await state.get_data()
    async with async_session_maker() as session:
        item = await _load_invoice_item(session, UUID(data["current_item_id"]))
        invoice = await _load_invoice(session, item.invoice_id)
        acceptance = await _get_or_create_acceptance(session, invoice, UUID(data["app_user_id"]))
        if dtype == "shortage":
            delta = -1 * (item.qty - qty_actual) * item.price
        elif dtype == "surplus":
            delta = (qty_actual - item.qty) * item.price
        else:
            delta = Decimal("0")
        disc = MvpDiscrepancy(
            acceptance_id=acceptance.id,
            invoice_item_id=item.id,
            product_id=item.product_id,
            type=dtype,
            qty_expected=item.qty,
            qty_actual=qty_actual,
            price=item.price,
            amount_delta=delta.quantize(Decimal("0.01")),
            comment=comment,
        )
        session.add(disc)
        await _upsert_check(session, acceptance, item, dtype, qty_actual, comment)
        acceptance.status = "discrepancy"
        invoice.order.status = "receiving"
        await session.commit()
    await state.set_state(None)
    await message.answer(f"✅ Расхождение сохранено. Корректировка суммы: {_money(delta)} ₸", reply_markup=back_menu(f"t_receive:{item.invoice_id}"))


async def _save_defect(message: Message, state: FSMContext, comment: str) -> None:
    data = await state.get_data()
    qty = _dec(data["defect_qty"])
    async with async_session_maker() as session:
        item = await _load_invoice_item(session, UUID(data["current_item_id"]))
        invoice = await _load_invoice(session, item.invoice_id)
        acceptance = await _get_or_create_acceptance(session, invoice, UUID(data["app_user_id"]))
        delta = -1 * qty * item.price
        session.add(
            MvpDiscrepancy(
                acceptance_id=acceptance.id,
                invoice_item_id=item.id,
                product_id=item.product_id,
                type="defect",
                qty_expected=item.qty,
                qty_actual=item.qty,
                qty_defect=qty,
                price=item.price,
                amount_delta=delta.quantize(Decimal("0.01")),
                telegram_photo_file_id=data.get("defect_photo_file_id"),
                comment=comment,
            )
        )
        await _upsert_check(session, acceptance, item, "defect", item.qty, comment)
        acceptance.status = "discrepancy"
        invoice.order.status = "receiving"
        await session.commit()
    await state.set_state(None)
    await message.answer(f"🧱 Брак зафиксирован. Корректировка суммы: {_money(delta)} ₸", reply_markup=back_menu(f"t_receive:{item.invoice_id}"))


async def _maybe_accept_all(session: AsyncSession, acceptance: MvpAcceptance) -> None:
    await session.refresh(acceptance, ["item_checks", "discrepancies"])
    invoice = await _load_invoice(session, acceptance.invoice_id)
    if len(acceptance.item_checks) >= len(invoice.items) and not acceptance.discrepancies:
        acceptance.status = "accepted"
        acceptance.accepted_at = datetime.now()
        invoice.order.status = "accepted"


async def _create_or_update_act(session: AsyncSession, acceptance: MvpAcceptance, invoice: MvpInvoice) -> MvpDiscrepancyAct:
    await session.refresh(acceptance, ["discrepancies"])
    total_delta = sum((d.amount_delta for d in acceptance.discrepancies), Decimal("0")).quantize(Decimal("0.01"))
    act = await session.scalar(select(MvpDiscrepancyAct).where(MvpDiscrepancyAct.acceptance_id == acceptance.id))
    if act is None:
        act = MvpDiscrepancyAct(acceptance_id=acceptance.id, number=f"ACT-{invoice.invoice_number}", status="created")
        session.add(act)
    act.original_sum = invoice.total_sum
    act.total_delta = total_delta
    act.corrected_sum = (invoice.total_sum + total_delta).quantize(Decimal("0.01"))
    acceptance.status = "discrepancy"
    return act


async def _load_act(session: AsyncSession, act_id) -> MvpDiscrepancyAct:
    act = await session.scalar(
        select(MvpDiscrepancyAct)
        .where(MvpDiscrepancyAct.id == act_id)
        .options(selectinload(MvpDiscrepancyAct.acceptance).selectinload(MvpAcceptance.discrepancies))
    )
    if act is None:
        raise ValueError("Акт не найден")
    return act


async def _store_acts(session: AsyncSession, store_id, status: str | None = None) -> list[MvpDiscrepancyAct]:
    stmt = (
        select(MvpDiscrepancyAct)
        .join(MvpAcceptance, MvpDiscrepancyAct.acceptance_id == MvpAcceptance.id)
        .join(Order, MvpAcceptance.order_id == Order.id)
        .where(Order.store_org_id == store_id)
        .options(selectinload(MvpDiscrepancyAct.acceptance).selectinload(MvpAcceptance.discrepancies))
        .order_by(MvpDiscrepancyAct.created_at.desc())
    )
    if status:
        stmt = stmt.where(MvpDiscrepancyAct.status == status)
    return list(await session.scalars(stmt))


async def _supplier_acts(session: AsyncSession, supplier_id, status: str | None = None) -> list[MvpDiscrepancyAct]:
    stmt = (
        select(MvpDiscrepancyAct)
        .join(MvpAcceptance, MvpDiscrepancyAct.acceptance_id == MvpAcceptance.id)
        .join(Order, MvpAcceptance.order_id == Order.id)
        .where(Order.supplier_org_id == supplier_id)
        .options(selectinload(MvpDiscrepancyAct.acceptance).selectinload(MvpAcceptance.discrepancies))
        .order_by(MvpDiscrepancyAct.created_at.desc())
    )
    if status:
        stmt = stmt.where(MvpDiscrepancyAct.status == status)
    return list(await session.scalars(stmt))


async def _create_invoice_from_payload(session: AsyncSession, store_id, user_id, payload: dict, telegram_file_id: str | None) -> MvpInvoice:
    store = await session.get(Organization, store_id)
    supplier = await session.scalar(select(Organization).where(Organization.name == SUPPLIER_NAME))
    if supplier is None:
        supplier = Organization(name=SUPPLIER_NAME, org_type="distributor", inn="880202002222")
        session.add(supplier)
        await session.flush()
    order = Order(store_org_id=store.id, supplier_org_id=supplier.id, status="receiving", created_by=user_id)
    session.add(order)
    await session.flush()
    invoice = MvpInvoice(
        order_id=order.id,
        supplier_name=payload["supplier_name"],
        invoice_number=payload["invoice_number"],
        invoice_date=date.today(),
        total_sum=Decimal("0"),
        telegram_file_id=telegram_file_id,
        ocr_status="confirmed",
        raw_ocr_json=payload,
    )
    session.add(invoice)
    await session.flush()
    total = Decimal("0")
    for row in payload["items"]:
        qty = _dec(row["qty"])
        price = _dec(row["price"])
        product = await _find_product(session, row.get("barcode"), row["name"])
        line_total = (qty * price).quantize(Decimal("0.01"))
        total += line_total
        session.add(
            MvpInvoiceItem(
                invoice_id=invoice.id,
                product_id=product.id if product else None,
                name=row["name"],
                barcode=row.get("barcode"),
                qty=qty,
                price=price,
                line_total=line_total,
                confidence=float(row.get("confidence") or 0.8),
                was_edited=bool(row.get("was_edited")),
            )
        )
        session.add(OrderItem(order_id=order.id, product_id=product.id if product else None, name=row["name"], qty_ordered=qty, price=price))
    invoice.total_sum = total.quantize(Decimal("0.01"))
    await session.commit()
    await session.refresh(invoice)
    return invoice


async def _find_product(session: AsyncSession, barcode: str | None, name: str) -> MvpProduct | None:
    if barcode:
        product = await session.scalar(select(MvpProduct).where(MvpProduct.barcode == barcode))
        if product:
            return product
    return await session.scalar(select(MvpProduct).where(func.lower(MvpProduct.name) == name.lower()))


def _mock_vlm_payload() -> dict:
    return {
        "supplier_name": SUPPLIER_NAME,
        "invoice_number": "AI-INV-001",
        "invoice_date": date.today().isoformat(),
        "items": [
            {"name": "Молоко 3.2%", "barcode": "4870000000011", "qty": 20, "price": 450, "confidence": 0.96},
            {"name": "Хлеб пшеничный", "barcode": "4870000000028", "qty": 30, "price": 180, "confidence": 0.91},
            {"name": "Coca-Cola 1L", "barcode": "4870000000035", "qty": 24, "price": 600, "confidence": 0.94},
        ],
    }


def _parse_invoice_text(text: str) -> dict:
    lower = text.lower()
    number = re.search(r"накладн\w*\s+([a-zа-я0-9-]+)", lower, re.IGNORECASE)
    items = []
    names = {"молоко": ("Молоко 3.2%", "4870000000011"), "хлеб": ("Хлеб пшеничный", "4870000000028"), "кола": ("Coca-Cola 1L", "4870000000035"), "cola": ("Coca-Cola 1L", "4870000000035")}
    pattern = re.compile(r"(молоко|хлеб|кола|cola)[^\d]{0,30}(\d+(?:[,.]\d+)?)\s*(?:шт|штук)?[^\d]{0,20}(?:по)?\s*(\d+(?:[,.]\d+)?)", re.IGNORECASE)
    for m in pattern.finditer(text):
        name, barcode = names[m.group(1).lower()]
        items.append({"name": name, "barcode": barcode, "qty": m.group(2), "price": m.group(3), "confidence": 0.85, "was_edited": False})
    if not items:
        items = _mock_vlm_payload()["items"]
    return {
        "supplier_name": SUPPLIER_NAME if "fresh" in lower or "поставщик" in lower else SUPPLIER_NAME,
        "store_name": STORE_NAME,
        "invoice_number": number.group(1).upper() if number else f"AI-{date.today():%m%d}",
        "invoice_date": date.today().isoformat(),
        "items": items,
    }


def _payload_preview(payload: dict) -> str:
    total = Decimal("0")
    lines = [
        "Я распознал накладную. Проверьте данные перед сохранением.",
        "",
        f"Поставщик: {payload['supplier_name']}",
        f"Номер: {payload['invoice_number']}",
        f"Дата: {payload['invoice_date']}",
        "",
        "Товары:",
    ]
    for idx, item in enumerate(payload["items"], 1):
        qty = _dec(item["qty"])
        price = _dec(item["price"])
        line_total = (qty * price).quantize(Decimal("0.01"))
        total += line_total
        lines.append(f"{idx}. {item['name']} — {_qty(qty)} шт × {_money(price)} ₸ = {_money(line_total)} ₸, confidence {float(item.get('confidence', 0)):.2f}")
    lines.append(f"\nИтого: {_money(total)} ₸")
    return "\n".join(lines)


def _ocr_preview_buttons() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="✅ Всё верно, сохранить", callback_data="t_ocr_save")],
            [InlineKeyboardButton(text="✏️ Исправить", callback_data="t_ocr_edit")],
            [InlineKeyboardButton(text="➕ Добавить товар", callback_data="t_ocr_add")],
            [InlineKeyboardButton(text="🗑 Удалить товар", callback_data="t_ocr_delete")],
            [InlineKeyboardButton(text="❌ Отмена", callback_data="t_ocr_cancel")],
        ]
    )


def _ocr_edit_buttons() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="Изменить поставщика", callback_data="t_ocr_field:supplier_name")],
            [InlineKeyboardButton(text="Изменить номер", callback_data="t_ocr_field:invoice_number")],
            [InlineKeyboardButton(text="Изменить дату", callback_data="t_ocr_field:invoice_date")],
            [InlineKeyboardButton(text="Изменить первый товар", callback_data="t_ocr_item:0:name")],
            [InlineKeyboardButton(text="Изменить количество первого товара", callback_data="t_ocr_item:0:qty")],
            [InlineKeyboardButton(text="Изменить цену первого товара", callback_data="t_ocr_item:0:price")],
            [InlineKeyboardButton(text="Назад", callback_data="t_ocr_back")],
        ]
    )


def _invoice_summary(invoice: MvpInvoice) -> str:
    return (
        f"📦 {invoice.invoice_number}\n"
        f"Поставщик: {invoice.supplier_name}\n"
        f"Статус заказа: {invoice.order.status}\n"
        f"OCR: {invoice.ocr_status}\n"
        f"Сумма: {_money(invoice.total_sum)} ₸\n"
        f"Позиций: {len(invoice.items)}"
    )


def _invoice_buttons(invoice_id) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="Открыть", callback_data=f"t_invoice:{invoice_id}")],
            [InlineKeyboardButton(text="Начать приёмку", callback_data=f"t_receive:{invoice_id}")],
            [InlineKeyboardButton(text="⬅️ Назад", callback_data="t_store_menu")],
        ]
    )


def _invoice_card_buttons(invoice_id) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="✅ Начать приёмку", callback_data=f"t_receive:{invoice_id}")],
            [InlineKeyboardButton(text="⬅️ Назад", callback_data="t_store_menu")],
            [InlineKeyboardButton(text="🏠 Главное меню", callback_data="t_main")],
        ]
    )


async def _invoice_card(session: AsyncSession, invoice: MvpInvoice) -> str:
    lines = [
        f"🧾 Накладная {invoice.invoice_number}",
        f"Поставщик: {invoice.supplier_name}",
        f"Статус заказа: {invoice.order.status}",
        f"Сумма: {_money(invoice.total_sum)} ₸",
        "",
        "Позиции:",
    ]
    for idx, item in enumerate(invoice.items, 1):
        lines.append(f"{idx}. {item.name}\n   По накладной: {_qty(item.qty)} шт × {_money(item.price)} ₸ = {_money(item.line_total)} ₸")
    return "\n".join(lines)


async def _acceptance_text(session: AsyncSession, acceptance: MvpAcceptance) -> str:
    invoice = await _load_invoice(session, acceptance.invoice_id)
    checks = {c.invoice_item_id: c for c in acceptance.item_checks}
    lines = ["Проверьте товары по накладной.", ""]
    for idx, item in enumerate(invoice.items, 1):
        check = checks.get(item.id)
        fact = "ещё не указан" if not check or check.qty_actual is None else f"{_qty(check.qty_actual)} шт"
        status = "не проверено" if not check else check.status
        lines.append(
            f"{idx}. {item.name}\n"
            f"   По накладной: {_qty(item.qty)} шт × {_money(item.price)} ₸ = {_money(item.line_total)} ₸\n"
            f"   Факт: {fact}\n"
            f"   Статус: {status}"
        )
    return "\n".join(lines)


def _acceptance_buttons(invoice: MvpInvoice) -> InlineKeyboardMarkup:
    rows = [[InlineKeyboardButton(text=f"Проверить {item.name}", callback_data=f"t_check_item:{item.id}")] for item in invoice.items]
    rows.append([InlineKeyboardButton(text="✅ Всё совпадает", callback_data=f"t_accept_invoice:{invoice.id}")])
    rows.append([InlineKeyboardButton(text="📄 Сформировать акт", callback_data=f"t_form_act:{invoice.id}")])
    rows.append([InlineKeyboardButton(text="⬅️ Назад", callback_data="t_store_menu")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _item_check_text(item: MvpInvoiceItem) -> str:
    return (
        f"Товар: {item.name}\n"
        f"Штрихкод: {item.barcode or '-'}\n"
        f"По накладной: {_qty(item.qty)} шт\n"
        f"Цена: {_money(item.price)} ₸\n\n"
        "Что сделать?"
    )


def _item_check_buttons(item_id, invoice_id) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="✅ Принято полностью", callback_data=f"t_item_accept:{item_id}")],
            [InlineKeyboardButton(text="➖ Недостача", callback_data=f"t_item_shortage:{item_id}")],
            [InlineKeyboardButton(text="➕ Излишек", callback_data=f"t_item_surplus:{item_id}")],
            [InlineKeyboardButton(text="🔁 Пересорт", callback_data=f"t_item_misgrade:{item_id}")],
            [InlineKeyboardButton(text="🧱 Брак", callback_data=f"t_item_defect:{item_id}")],
            [InlineKeyboardButton(text="📸 Найти товар по фото/числу", callback_data=f"t_item_find:{invoice_id}")],
            [InlineKeyboardButton(text="💬 Добавить комментарий", callback_data=f"t_item_comment:{item_id}")],
            [InlineKeyboardButton(text="⬅️ Назад", callback_data=f"t_receive:{invoice_id}")],
        ]
    )


def _confirm_buttons(confirm: str, change: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="✅ Подтвердить", callback_data=confirm)],
            [InlineKeyboardButton(text="✏️ Изменить", callback_data=change)],
            [InlineKeyboardButton(text="❌ Отмена", callback_data="t_store_menu")],
        ]
    )


def _skip_comment_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="⏭ Пропустить комментарий", callback_data="t_skip_comment")]])


async def _act_text(session: AsyncSession, act: MvpDiscrepancyAct) -> str:
    await session.refresh(act, ["acceptance"])
    invoice = await _load_invoice(session, act.acceptance.invoice_id)
    await session.refresh(act.acceptance, ["discrepancies"])
    lines = [
        "⚠️ Акт расхождений",
        f"Накладная: {invoice.invoice_number}",
        f"Магазин: {STORE_NAME}",
        f"Поставщик: {invoice.supplier_name}",
        "",
        f"Оригинальная сумма: {_money(act.original_sum)} ₸",
        f"Корректировка: {_money(act.total_delta)} ₸",
        f"Итог после корректировки: {_money(act.corrected_sum)} ₸",
        "",
        "Расхождения:",
    ]
    for idx, d in enumerate(act.acceptance.discrepancies, 1):
        item = await session.get(MvpInvoiceItem, d.invoice_item_id) if d.invoice_item_id else None
        lines.append(
            f"{idx}. {_dtype_ru(d.type)} — {item.name if item else '-'}\n"
            f"   Ожидали: {_qty(d.qty_expected)}\n"
            f"   Факт: {_qty(d.qty_actual or 0)}\n"
            f"   Брак: {_qty(d.qty_defect or 0)}\n"
            f"   Сумма: {_money(d.amount_delta)} ₸\n"
            f"   Фото: {'прикреплено' if d.telegram_photo_file_id else 'нет'}\n"
            f"   Комментарий: {d.comment or '-'}"
        )
    if act.supplier_comment:
        lines.append(f"\nКомментарий поставщика: {act.supplier_comment}")
    return "\n".join(lines)


def _act_store_buttons(act_id) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="📤 Отправить поставщику", callback_data=f"t_send_act:{act_id}")],
            [InlineKeyboardButton(text="✏️ Редактировать расхождения", callback_data="t_store_menu")],
            [InlineKeyboardButton(text="⬅️ Назад", callback_data="t_store_menu")],
        ]
    )


def _act_summary(act: MvpDiscrepancyAct) -> str:
    return f"⚠️ {act.number}\nКорректировка: {_money(act.total_delta)} ₸\nСтатус: {act.status}"


def _supplier_act_buttons(act_id) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="Открыть акт", callback_data=f"t_supplier_act:{act_id}")],
            [InlineKeyboardButton(text="📸 Смотреть фото брака", callback_data=f"t_act_photos:{act_id}")],
            [InlineKeyboardButton(text="Принять акт", callback_data=f"t_act_accept:{act_id}")],
            [InlineKeyboardButton(text="Отклонить акт", callback_data=f"t_act_reject:{act_id}")],
            [InlineKeyboardButton(text="Назад", callback_data="t_supplier")],
        ]
    )


def _supplier_act_detail_buttons(act_id) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="✅ Принять акт", callback_data=f"t_act_accept:{act_id}")],
            [InlineKeyboardButton(text="❌ Отклонить акт", callback_data=f"t_act_reject:{act_id}")],
            [InlineKeyboardButton(text="📸 Смотреть фото брака", callback_data=f"t_act_photos:{act_id}")],
            [InlineKeyboardButton(text="💬 Комментарий поставщика", callback_data=f"t_act_comment:{act_id}")],
            [InlineKeyboardButton(text="⬅️ Назад", callback_data="t_supplier")],
        ]
    )


def _dec(value) -> Decimal:
    try:
        return Decimal(str(value).replace(",", ".")).quantize(Decimal("0.001"))
    except InvalidOperation as exc:
        raise ValueError("Неверное число") from exc


def _is_number(value: str) -> bool:
    try:
        _dec(value)
        return True
    except ValueError:
        return False


def _money(value: Decimal) -> str:
    sign = "-" if Decimal(value) < 0 else ""
    value = abs(Decimal(value))
    return sign + f"{value:,.0f}".replace(",", " ")


def _qty(value: Decimal) -> str:
    return format(Decimal(value).normalize(), "f")


def _dtype_ru(dtype: str) -> str:
    return {"shortage": "Недостача", "surplus": "Излишек", "misgrade": "Пересорт", "defect": "Брак"}.get(dtype, dtype)
