import re
from datetime import date
from decimal import Decimal, InvalidOperation

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, KeyboardButton, Message, ReplyKeyboardMarkup
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.db.models import AcceptanceItem, Company, DiscrepancyAct, DiscrepancyItem, Invoice, InvoiceItem, User
from app.db.seed_demo import DEMO_INVOICE_NUMBER, DEMO_ITEMS, DEMO_SHOP, DEMO_SUPPLIER, seed_demo_data
from app.db.session import async_session_maker
from app.enums import AcceptanceStatus, CompanyType, DiscrepancyActStatus, DiscrepancyType, InvoiceStatus, UserRole

router = Router()


class MvpState(StatesGroup):
    shortage_qty = State()
    substitution_name = State()
    substitution_qty = State()
    damaged_qty = State()
    damaged_photo = State()
    damaged_comment = State()
    reject_comment = State()
    supplier_comment = State()
    item_comment = State()
    item_photo = State()
    ai_text = State()
    ai_edit_value = State()
    ai_add_name = State()
    ai_add_qty = State()
    ai_add_price = State()
    edit_value = State()
    add_item_name = State()
    add_item_qty = State()
    add_item_price = State()


def main_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="🏪 Я магазин", callback_data="mvp_shop")],
            [InlineKeyboardButton(text="🚚 Я поставщик", callback_data="mvp_supplier")],
            [InlineKeyboardButton(text="📄 Демо-накладная", callback_data="mvp_demo")],
            [InlineKeyboardButton(text="🤖 Заполнить через ИИ", callback_data="mvp_ai")],
            [InlineKeyboardButton(text="ℹ️ Помощь", callback_data="mvp_help")],
        ]
    )


def shop_menu() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text="📦 Мои накладные"), KeyboardButton(text="✅ Начать приёмку")],
            [KeyboardButton(text="⚠️ Мои расхождения"), KeyboardButton(text="📸 Загрузить фото/PDF накладной")],
            [KeyboardButton(text="🤖 Заполнить накладную через ИИ")],
            [KeyboardButton(text="⬅️ Главное меню")],
        ],
        resize_keyboard=True,
    )


def supplier_menu() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text="🧾 Создать накладную"), KeyboardButton(text="📦 Мои накладные")],
            [KeyboardButton(text="⚠️ Акты расхождений")],
            [KeyboardButton(text="✅ Принятые акты"), KeyboardButton(text="❌ Отклонённые акты")],
            [KeyboardButton(text="⬅️ Главное меню")],
        ],
        resize_keyboard=True,
    )


def back_inline(to: str = "mvp_shop") -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="⬅️ Назад", callback_data=to)]])


def invoice_actions(invoice_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text=f"Открыть {DEMO_INVOICE_NUMBER}", callback_data=f"mvp_invoice:{invoice_id}")],
            [InlineKeyboardButton(text="✅ Начать приёмку", callback_data=f"mvp_check_items:{invoice_id}")],
            [InlineKeyboardButton(text="⬅️ Назад", callback_data="mvp_shop")],
        ]
    )


def invoice_card_actions(invoice_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="✅ Принять всё без расхождений", callback_data=f"mvp_accept_all:{invoice_id}")],
            [InlineKeyboardButton(text="✏️ Проверить позиции", callback_data=f"mvp_check_items:{invoice_id}")],
            [InlineKeyboardButton(text="⚠️ Добавить расхождение", callback_data=f"mvp_check_items:{invoice_id}")],
            [InlineKeyboardButton(text="✏️ Редактировать позиции", callback_data=f"mvp_edit_items:{invoice_id}")],
            [InlineKeyboardButton(text="📄 Сформировать акт", callback_data=f"mvp_form_act:{invoice_id}")],
            [InlineKeyboardButton(text="⬅️ Назад", callback_data="mvp_shop_invoices")],
        ]
    )


def item_list_keyboard(invoice: Invoice) -> InlineKeyboardMarkup:
    rows = [[InlineKeyboardButton(text=item.product_name, callback_data=f"mvp_item:{item.id}")] for item in invoice.items]
    rows.append([InlineKeyboardButton(text="⬅️ Назад к накладной", callback_data=f"mvp_invoice:{invoice.id}")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def item_actions(item_id: int, invoice_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="✅ Принято полностью", callback_data=f"mvp_item_accept:{item_id}")],
            [InlineKeyboardButton(text="➖ Недостача", callback_data=f"mvp_item_shortage:{item_id}")],
            [InlineKeyboardButton(text="🔁 Пересорт", callback_data=f"mvp_item_substitution:{item_id}")],
            [InlineKeyboardButton(text="🧱 Брак", callback_data=f"mvp_item_damaged:{item_id}")],
            [InlineKeyboardButton(text="➕ Излишек", callback_data=f"mvp_item_surplus:{item_id}")],
            [InlineKeyboardButton(text="💬 Добавить комментарий", callback_data=f"mvp_item_comment:{item_id}")],
            [InlineKeyboardButton(text="📸 Добавить фото", callback_data=f"mvp_item_photo:{item_id}")],
            [InlineKeyboardButton(text="⬅️ Назад к позициям", callback_data=f"mvp_check_items:{invoice_id}")],
        ]
    )


def confirm_shortage_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="✅ Подтвердить недостачу", callback_data="mvp_shortage_confirm")],
            [InlineKeyboardButton(text="✏️ Изменить количество", callback_data="mvp_shortage_change")],
            [InlineKeyboardButton(text="❌ Отмена", callback_data="mvp_cancel_item_flow")],
        ]
    )


def confirm_generic_keyboard(confirm: str, change: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="✅ Подтвердить", callback_data=confirm)],
            [InlineKeyboardButton(text="✏️ Изменить", callback_data=change)],
            [InlineKeyboardButton(text="❌ Отмена", callback_data="mvp_cancel_item_flow")],
        ]
    )


def damaged_photo_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="⏭ Пропустить фото", callback_data="mvp_damaged_skip_photo")]])


def damaged_comment_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="⏭ Пропустить комментарий", callback_data="mvp_damaged_skip_comment")]])


def act_keyboard(act_id: int, supplier_view: bool = False) -> InlineKeyboardMarkup:
    if supplier_view:
        return InlineKeyboardMarkup(
            inline_keyboard=[
                [InlineKeyboardButton(text="✅ Принять акт", callback_data=f"mvp_act_approve:{act_id}")],
                [InlineKeyboardButton(text="❌ Отклонить акт", callback_data=f"mvp_act_reject:{act_id}")],
                [InlineKeyboardButton(text="📸 Смотреть фото", callback_data=f"mvp_act_photos:{act_id}")],
                [InlineKeyboardButton(text="💬 Добавить комментарий", callback_data=f"mvp_act_comment:{act_id}")],
                [InlineKeyboardButton(text="⬅️ Назад", callback_data="mvp_supplier_acts")],
            ]
        )
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="📤 Отправить поставщику", callback_data=f"mvp_act_send:{act_id}")],
            [InlineKeyboardButton(text="✏️ Редактировать расхождения", callback_data=f"mvp_check_items_act:{act_id}")],
            [InlineKeyboardButton(text="⬅️ Назад", callback_data="mvp_shop")],
        ]
    )


def ai_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="✅ Создать накладную", callback_data="mvp_ai_create")],
            [InlineKeyboardButton(text="✏️ Изменить", callback_data="mvp_ai_edit")],
            [InlineKeyboardButton(text="➕ Добавить товар", callback_data="mvp_ai_add_item")],
            [InlineKeyboardButton(text="❌ Отмена", callback_data="mvp_ai_cancel")],
        ]
    )


@router.message(Command("start"))
async def start(message: Message) -> None:
    await message.answer(_welcome(), reply_markup=main_keyboard())


@router.message(Command("help"))
@router.callback_query(F.data == "mvp_help")
async def help_handler(event: Message | CallbackQuery) -> None:
    text = (
        "ℹ️ Помощь\n\n"
        "1. Нажмите /demo, чтобы создать демо-накладную.\n"
        "2. Откройте /shop → 📦 Мои накладные.\n"
        "3. Проверьте позиции и сформируйте акт.\n"
        "4. Откройте /supplier → ⚠️ Акты расхождений и примите акт.\n\n"
        "Команды: /start, /demo, /shop, /supplier, /invoices, /acts, /ai_invoice."
    )
    if isinstance(event, CallbackQuery):
        await event.message.answer(text)
        await event.answer()
    else:
        await event.answer(text)


@router.message(F.text == "⬅️ Главное меню")
async def main_menu(message: Message) -> None:
    await message.answer(_welcome(), reply_markup=main_keyboard())


@router.message(Command("shop"))
@router.callback_query(F.data == "mvp_shop")
async def shop(event: Message | CallbackQuery) -> None:
    text = "🏪 Меню магазина\nОткройте накладные и начните приёмку товара."
    if isinstance(event, CallbackQuery):
        await event.message.answer(text, reply_markup=shop_menu())
        await event.answer()
    else:
        await event.answer(text, reply_markup=shop_menu())


@router.message(Command("supplier"))
@router.callback_query(F.data == "mvp_supplier")
async def supplier(event: Message | CallbackQuery) -> None:
    text = "🚚 Меню поставщика\nСоздайте накладную или проверьте акты расхождений от магазина."
    if isinstance(event, CallbackQuery):
        await event.message.answer(text, reply_markup=supplier_menu())
        await event.answer()
    else:
        await event.answer(text, reply_markup=supplier_menu())


@router.message(Command("demo"))
@router.callback_query(F.data == "mvp_demo")
async def demo_invoice(event: Message | CallbackQuery) -> None:
    async with async_session_maker() as session:
        await seed_demo_data(session)
    text = "📄 Демо-накладная создана. Откройте: 🏪 Я магазин → 📦 Мои накладные"
    if isinstance(event, CallbackQuery):
        await event.message.answer(text, reply_markup=main_keyboard())
        await event.answer()
    else:
        await event.answer(text, reply_markup=main_keyboard())


@router.message(Command("invoices"))
@router.message(F.text == "📦 Мои накладные")
@router.callback_query(F.data == "mvp_shop_invoices")
async def shop_invoices(event: Message | CallbackQuery) -> None:
    async with async_session_maker() as session:
        invoices = await _demo_invoices(session)
    target = event.message if isinstance(event, CallbackQuery) else event
    if not invoices:
        await target.answer("Пока накладных нет. Нажмите /demo, чтобы создать тестовую накладную.")
    else:
        for invoice in invoices:
            await target.answer(_invoice_list_text(invoice), reply_markup=invoice_actions(invoice.id))
    if isinstance(event, CallbackQuery):
        await event.answer()


@router.message(F.text == "✅ Начать приёмку")
async def start_acceptance(message: Message) -> None:
    async with async_session_maker() as session:
        invoice = await _get_demo_invoice(session)
    if invoice is None:
        await message.answer("Пока накладных нет. Нажмите /demo, чтобы создать тестовую накладную.")
        return
    await message.answer("✅ Выберите товар для проверки:", reply_markup=item_list_keyboard(invoice))


@router.callback_query(F.data.startswith("mvp_invoice:"))
async def invoice_card(callback: CallbackQuery) -> None:
    invoice_id = int(callback.data.split(":")[1])
    async with async_session_maker() as session:
        invoice = await _load_invoice(session, invoice_id)
        text = await _invoice_card_text(session, invoice)
    await callback.message.answer(
        text
        + "\n\nПроверьте товары. Если всё совпадает — нажмите «Принять всё». "
        "Если есть недостача, пересорт или брак — выберите «Проверить позиции».",
        reply_markup=invoice_card_actions(invoice.id),
    )
    await callback.answer()


@router.callback_query(F.data.startswith("mvp_check_items:"))
async def check_items(callback: CallbackQuery) -> None:
    invoice_id = int(callback.data.split(":")[1])
    async with async_session_maker() as session:
        invoice = await _load_invoice(session, invoice_id)
    await callback.message.answer("✏️ Выберите позицию для проверки:", reply_markup=item_list_keyboard(invoice))
    await callback.answer()


@router.callback_query(F.data.startswith("mvp_check_items_act:"))
async def check_items_from_act(callback: CallbackQuery) -> None:
    act_id = int(callback.data.split(":")[1])
    async with async_session_maker() as session:
        act = await _load_act(session, act_id)
        invoice = await _load_invoice(session, act.invoice_id)
    await callback.message.answer("✏️ Выберите позицию для редактирования расхождений:", reply_markup=item_list_keyboard(invoice))
    await callback.answer()


@router.callback_query(F.data.startswith("mvp_item:"))
async def item_card(callback: CallbackQuery) -> None:
    item_id = int(callback.data.split(":")[1])
    async with async_session_maker() as session:
        item = await _load_item(session, item_id)
        status_text = await _position_status_text(session, item)
    await callback.message.answer(status_text, reply_markup=item_actions(item.id, item.invoice_id))
    await callback.answer()


@router.callback_query(F.data.startswith("mvp_item_accept:"))
async def accept_item(callback: CallbackQuery) -> None:
    item_id = int(callback.data.split(":")[1])
    async with async_session_maker() as session:
        item = await _load_item(session, item_id)
        await _upsert_acceptance(session, item, item.expected_quantity, AcceptanceStatus.ACCEPTED, None)
        await _delete_item_discrepancies(session, item.id)
        await session.commit()
    await callback.message.answer("✅ Позиция отмечена как принята полностью.", reply_markup=back_inline(f"mvp_check_items:{item.invoice_id}"))
    await callback.answer()


@router.callback_query(F.data.startswith("mvp_item_shortage:"))
async def shortage_start(callback: CallbackQuery, state: FSMContext) -> None:
    item_id = int(callback.data.split(":")[1])
    await state.update_data(item_id=item_id)
    await state.set_state(MvpState.shortage_qty)
    await callback.message.answer("➖ Сколько фактически пришло?")
    await callback.answer()


@router.message(MvpState.shortage_qty)
async def shortage_qty(message: Message, state: FSMContext) -> None:
    try:
        actual = _dec(message.text)
    except ValueError:
        await message.answer("Введите число, например 17.")
        return
    data = await state.get_data()
    async with async_session_maker() as session:
        item = await _load_item(session, data["item_id"])
        diff = Decimal(item.expected_quantity) - actual
        amount = (diff * Decimal(item.unit_price)).quantize(Decimal("0.01"))
    await state.update_data(actual_quantity=str(actual), difference_quantity=str(diff), difference_amount=str(amount))
    await message.answer(
        "➖ Недостача по товару:\n"
        f"{item.product_name}\n\n"
        f"По накладной: {_qty(item.expected_quantity)} шт\n"
        f"Фактически: {_qty(actual)} шт\n"
        f"Недостача: {_qty(diff)} шт\n"
        f"Сумма расхождения: {_money(amount)} ₸",
        reply_markup=confirm_shortage_keyboard(),
    )


@router.callback_query(F.data == "mvp_shortage_change")
async def shortage_change(callback: CallbackQuery, state: FSMContext) -> None:
    await state.set_state(MvpState.shortage_qty)
    await callback.message.answer("Введите фактическое количество ещё раз:")
    await callback.answer()


@router.callback_query(F.data == "mvp_shortage_confirm")
async def shortage_confirm(callback: CallbackQuery, state: FSMContext) -> None:
    data = await state.get_data()
    async with async_session_maker() as session:
        item = await _load_item(session, data["item_id"])
        invoice = await _load_invoice(session, item.invoice_id)
        await _upsert_acceptance(session, item, Decimal(data["actual_quantity"]), AcceptanceStatus.SHORTAGE, "Недостача")
        await _upsert_discrepancy(
            session,
            invoice,
            item,
            DiscrepancyType.SHORTAGE,
            Decimal(data["actual_quantity"]),
            Decimal(data["difference_quantity"]),
            Decimal(data["difference_amount"]),
            comment="Недостача",
        )
        await session.commit()
    await state.clear()
    await callback.message.answer("✅ Недостача подтверждена и сохранена.", reply_markup=back_inline(f"mvp_check_items:{item.invoice_id}"))
    await callback.answer()


@router.callback_query(F.data.startswith("mvp_item_substitution:"))
async def substitution_start(callback: CallbackQuery, state: FSMContext) -> None:
    item_id = int(callback.data.split(":")[1])
    await state.update_data(item_id=item_id)
    await state.set_state(MvpState.substitution_name)
    await callback.message.answer("🔁 Какой товар фактически пришёл вместо этого?")
    await callback.answer()


@router.message(MvpState.substitution_name)
async def substitution_name(message: Message, state: FSMContext) -> None:
    await state.update_data(replacement_name=message.text.strip())
    await state.set_state(MvpState.substitution_qty)
    await message.answer("Сколько штук пришло?")


@router.message(MvpState.substitution_qty)
async def substitution_qty(message: Message, state: FSMContext) -> None:
    try:
        qty = _dec(message.text)
    except ValueError:
        await message.answer("Введите количество числом.")
        return
    data = await state.get_data()
    async with async_session_maker() as session:
        item = await _load_item(session, data["item_id"])
    await state.update_data(actual_quantity=str(qty))
    await message.answer(
        "🔁 Пересорт:\n"
        f"Ожидали: {item.product_name}\n"
        f"Пришло: {data['replacement_name']}\n"
        f"Количество: {_qty(qty)} шт",
        reply_markup=confirm_generic_keyboard("mvp_substitution_confirm", "mvp_substitution_change"),
    )


@router.callback_query(F.data == "mvp_substitution_change")
async def substitution_change(callback: CallbackQuery, state: FSMContext) -> None:
    await state.set_state(MvpState.substitution_name)
    await callback.message.answer("Введите фактически пришедший товар ещё раз:")
    await callback.answer()


@router.callback_query(F.data == "mvp_substitution_confirm")
async def substitution_confirm(callback: CallbackQuery, state: FSMContext) -> None:
    data = await state.get_data()
    async with async_session_maker() as session:
        item = await _load_item(session, data["item_id"])
        invoice = await _load_invoice(session, item.invoice_id)
        actual = Decimal(data["actual_quantity"])
        await _upsert_acceptance(session, item, actual, AcceptanceStatus.SUBSTITUTION, "Пересорт")
        await _upsert_discrepancy(
            session,
            invoice,
            item,
            DiscrepancyType.SUBSTITUTION,
            actual,
            actual,
            Decimal("0"),
            replacement_product_name=data["replacement_name"],
            comment="Пересорт",
        )
        await session.commit()
    await state.clear()
    await callback.message.answer("✅ Пересорт сохранён.", reply_markup=back_inline(f"mvp_check_items:{item.invoice_id}"))
    await callback.answer()


@router.callback_query(F.data.startswith("mvp_item_damaged:"))
async def damaged_start(callback: CallbackQuery, state: FSMContext) -> None:
    item_id = int(callback.data.split(":")[1])
    await state.update_data(item_id=item_id)
    await state.set_state(MvpState.damaged_qty)
    await callback.message.answer("🧱 Сколько единиц товара с браком?")
    await callback.answer()


@router.message(MvpState.damaged_qty)
async def damaged_qty(message: Message, state: FSMContext) -> None:
    try:
        qty = _dec(message.text)
    except ValueError:
        await message.answer("Введите количество числом.")
        return
    await state.update_data(damaged_qty=str(qty), photo_file_id=None)
    await state.set_state(MvpState.damaged_photo)
    await message.answer("📸 Прикрепите фото брака или нажмите «Пропустить фото».", reply_markup=damaged_photo_keyboard())


@router.callback_query(F.data == "mvp_damaged_skip_photo")
async def damaged_skip_photo(callback: CallbackQuery, state: FSMContext) -> None:
    await state.set_state(MvpState.damaged_comment)
    await callback.message.answer("💬 Добавьте комментарий к браку. Например: упаковка повреждена.", reply_markup=damaged_comment_keyboard())
    await callback.answer()


@router.message(MvpState.damaged_photo, F.photo)
async def damaged_photo(message: Message, state: FSMContext) -> None:
    await state.update_data(photo_file_id=message.photo[-1].file_id)
    await state.set_state(MvpState.damaged_comment)
    await message.answer("💬 Добавьте комментарий к браку. Например: упаковка повреждена.", reply_markup=damaged_comment_keyboard())


@router.callback_query(F.data == "mvp_damaged_skip_comment")
async def damaged_skip_comment(callback: CallbackQuery, state: FSMContext) -> None:
    await _save_damaged(callback.message, state, "")
    await callback.answer()


@router.message(MvpState.damaged_comment)
async def damaged_comment(message: Message, state: FSMContext) -> None:
    await _save_damaged(message, state, message.text.strip())


@router.callback_query(F.data.startswith("mvp_item_surplus:"))
async def surplus_info(callback: CallbackQuery) -> None:
    await callback.message.answer("➕ Излишек в MVP добавляется как отдельное расхождение. Для демо используйте недостачу, пересорт или брак.", reply_markup=back_inline())
    await callback.answer()


@router.callback_query(F.data.startswith("mvp_item_comment:"))
async def comment_start(callback: CallbackQuery, state: FSMContext) -> None:
    await state.update_data(item_id=int(callback.data.split(":")[1]))
    await state.set_state(MvpState.item_comment)
    await callback.message.answer("💬 Введите комментарий к позиции:")
    await callback.answer()


@router.message(MvpState.item_comment)
async def save_item_comment(message: Message, state: FSMContext) -> None:
    data = await state.get_data()
    async with async_session_maker() as session:
        item = await _load_item(session, data["item_id"])
        await _upsert_acceptance(session, item, item.expected_quantity, AcceptanceStatus.NOT_CHECKED, message.text.strip())
        await session.commit()
    await state.clear()
    await message.answer("✅ Комментарий сохранён.", reply_markup=back_inline(f"mvp_item:{item.id}"))


@router.callback_query(F.data.startswith("mvp_item_photo:"))
async def photo_start(callback: CallbackQuery, state: FSMContext) -> None:
    await state.update_data(item_id=int(callback.data.split(":")[1]))
    await state.set_state(MvpState.item_photo)
    await callback.message.answer("📸 Отправьте фото к позиции:")
    await callback.answer()


@router.message(MvpState.item_photo, F.photo)
async def save_item_photo(message: Message, state: FSMContext) -> None:
    data = await state.get_data()
    async with async_session_maker() as session:
        item = await _load_item(session, data["item_id"])
        invoice = await _load_invoice(session, item.invoice_id)
        await _upsert_discrepancy(
            session,
            invoice,
            item,
            DiscrepancyType.DAMAGED,
            Decimal("0"),
            Decimal("0"),
            Decimal("0"),
            photo_file_id=message.photo[-1].file_id,
            comment="Фото к позиции",
        )
        await session.commit()
    await state.clear()
    await message.answer("✅ Фото прикреплено.", reply_markup=back_inline(f"mvp_item:{item.id}"))


@router.callback_query(F.data == "mvp_cancel_item_flow")
async def cancel_item_flow(callback: CallbackQuery, state: FSMContext) -> None:
    data = await state.get_data()
    item_id = data.get("item_id")
    await state.clear()
    await callback.message.answer("❌ Действие отменено.", reply_markup=back_inline(f"mvp_item:{item_id}" if item_id else "mvp_shop"))
    await callback.answer()


@router.callback_query(F.data.startswith("mvp_form_act:"))
async def form_act(callback: CallbackQuery) -> None:
    invoice_id = int(callback.data.split(":")[1])
    async with async_session_maker() as session:
        invoice = await _load_invoice(session, invoice_id)
        act = await _ensure_act(session, invoice)
        await _recalculate_act(session, act)
        if not act.items:
            await session.commit()
            await callback.message.answer(
                "Расхождений нет. Можно принять накладную полностью.",
                reply_markup=InlineKeyboardMarkup(
                    inline_keyboard=[[InlineKeyboardButton(text="✅ Принять накладную", callback_data=f"mvp_accept_all:{invoice.id}")]]
                ),
            )
            await callback.answer()
            return
        invoice.status = InvoiceStatus.DISCREPANCY_CREATED
        act.status = DiscrepancyActStatus.CREATED
        await session.commit()
        act_id = act.id
    async with async_session_maker() as session:
        act = await _load_act(session, act_id)
        await callback.message.answer(await _act_text(session, act), reply_markup=act_keyboard(act.id))
    await callback.answer()


@router.callback_query(F.data.startswith("mvp_act_send:"))
async def send_act(callback: CallbackQuery) -> None:
    act_id = int(callback.data.split(":")[1])
    async with async_session_maker() as session:
        act = await _load_act(session, act_id)
        act.status = DiscrepancyActStatus.SENT
        act.invoice.status = InvoiceStatus.DISCREPANCY_CREATED
        await session.commit()
    await callback.message.answer("📤 Акт отправлен поставщику.")
    await callback.answer()


@router.message(Command("acts"))
@router.message(F.text.in_({"⚠️ Акты расхождений", "⚠️ Мои расхождения"}))
@router.callback_query(F.data == "mvp_supplier_acts")
async def acts(event: Message | CallbackQuery) -> None:
    async with async_session_maker() as session:
        acts_ = list(
            await session.scalars(
                select(DiscrepancyAct)
                .join(Invoice)
                .where(Invoice.invoice_number == DEMO_INVOICE_NUMBER)
                .options(selectinload(DiscrepancyAct.invoice), selectinload(DiscrepancyAct.items))
                .order_by(DiscrepancyAct.id.desc())
            )
        )
    target = event.message if isinstance(event, CallbackQuery) else event
    if not acts_:
        await target.answer("Пока актов расхождений нет.")
    else:
        for act in acts_:
            await target.answer(_act_summary(act), reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text="Открыть акт", callback_data=f"mvp_supplier_act:{act.id}")],
                [InlineKeyboardButton(text="⬅️ Назад", callback_data="mvp_supplier")],
            ]))
    if isinstance(event, CallbackQuery):
        await event.answer()


@router.message(F.text.in_({"✅ Принятые акты", "❌ Отклонённые акты"}))
async def filtered_acts(message: Message) -> None:
    status = DiscrepancyActStatus.APPROVED if message.text.startswith("✅") else DiscrepancyActStatus.REJECTED
    async with async_session_maker() as session:
        acts_ = list(
            await session.scalars(
                select(DiscrepancyAct)
                .where(DiscrepancyAct.status == status)
                .options(selectinload(DiscrepancyAct.invoice), selectinload(DiscrepancyAct.items))
            )
        )
    if not acts_:
        await message.answer("Пока актов в этом статусе нет.")
        return
    for act in acts_:
        await message.answer(_act_summary(act), reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="Открыть акт", callback_data=f"mvp_supplier_act:{act.id}")]
        ]))


@router.callback_query(F.data.startswith("mvp_supplier_act:"))
async def supplier_open_act(callback: CallbackQuery) -> None:
    act_id = int(callback.data.split(":")[1])
    async with async_session_maker() as session:
        act = await _load_act(session, act_id)
        text = await _act_text(session, act)
    await callback.message.answer(text, reply_markup=act_keyboard(act_id, supplier_view=True))
    await callback.answer()


@router.callback_query(F.data.startswith("mvp_act_photos:"))
async def act_photos(callback: CallbackQuery) -> None:
    act_id = int(callback.data.split(":")[1])
    async with async_session_maker() as session:
        act = await _load_act(session, act_id)
        photos = [item.photo_file_id for item in act.items if item.photo_file_id]
    if not photos:
        await callback.message.answer("Фото к этому акту не прикреплены.")
    else:
        for file_id in photos:
            await callback.bot.send_photo(callback.message.chat.id, file_id)
    await callback.answer()


@router.callback_query(F.data.startswith("mvp_act_approve:"))
async def approve_act(callback: CallbackQuery) -> None:
    act_id = int(callback.data.split(":")[1])
    async with async_session_maker() as session:
        act = await _load_act(session, act_id)
        act.status = DiscrepancyActStatus.APPROVED
        act.invoice.status = InvoiceStatus.DISCREPANCY_APPROVED
        amount = act.total_difference_amount
        await session.commit()
    await callback.message.answer(f"✅ Акт принят. Сумма счёта должна быть скорректирована на {_money(amount)} ₸.")
    await callback.answer()


@router.callback_query(F.data.startswith("mvp_act_reject:"))
async def reject_act_start(callback: CallbackQuery, state: FSMContext) -> None:
    await state.update_data(act_id=int(callback.data.split(":")[1]))
    await state.set_state(MvpState.reject_comment)
    await callback.message.answer("❌ Укажите причину отклонения.")
    await callback.answer()


@router.message(MvpState.reject_comment)
async def reject_act_finish(message: Message, state: FSMContext) -> None:
    data = await state.get_data()
    async with async_session_maker() as session:
        act = await _load_act(session, data["act_id"])
        act.status = DiscrepancyActStatus.REJECTED
        act.invoice.status = InvoiceStatus.DISCREPANCY_REJECTED
        act.supplier_comment = message.text.strip()
        await session.commit()
    await state.clear()
    await message.answer("❌ Акт отклонён. Комментарий сохранён.")


@router.callback_query(F.data.startswith("mvp_act_comment:"))
async def supplier_comment_start(callback: CallbackQuery, state: FSMContext) -> None:
    await state.update_data(act_id=int(callback.data.split(":")[1]))
    await state.set_state(MvpState.supplier_comment)
    await callback.message.answer("💬 Введите комментарий поставщика:")
    await callback.answer()


@router.message(MvpState.supplier_comment)
async def supplier_comment_finish(message: Message, state: FSMContext) -> None:
    data = await state.get_data()
    async with async_session_maker() as session:
        act = await _load_act(session, data["act_id"])
        act.supplier_comment = message.text.strip()
        await session.commit()
    await state.clear()
    await message.answer("✅ Комментарий поставщика сохранён.")


@router.message(Command("ai_invoice"))
@router.message(F.text.in_({"🤖 Заполнить через ИИ", "🤖 Заполнить накладную через ИИ"}))
@router.callback_query(F.data == "mvp_ai")
async def ai_invoice_start(event: Message | CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    await state.set_state(MvpState.ai_text)
    text = (
        "🤖 Опишите накладную обычным текстом.\n\n"
        "Например:\n"
        "Поставщик FreshFood, магазин Береке, накладная 123 от 30 мая. "
        "Молоко 20 штук по 450, хлеб 30 штук по 180, кола 24 штуки по 600."
    )
    if isinstance(event, CallbackQuery):
        await event.message.answer(text)
        await event.answer()
    else:
        await event.answer(text)


@router.message(MvpState.ai_text)
async def ai_invoice_parse(message: Message, state: FSMContext) -> None:
    draft = _parse_ai_invoice(message.text)
    await state.update_data(ai_draft=draft)
    await message.answer(_ai_draft_text(draft), reply_markup=ai_keyboard())


@router.callback_query(F.data == "mvp_ai_create")
async def ai_invoice_create(callback: CallbackQuery, state: FSMContext) -> None:
    data = await state.get_data()
    draft = data.get("ai_draft")
    if not draft:
        await callback.message.answer("Черновик не найден. Запустите /ai_invoice ещё раз.")
        await callback.answer()
        return
    async with async_session_maker() as session:
        invoice = await _create_invoice_from_draft(session, draft)
    await state.clear()
    await callback.message.answer(f"✅ Накладная {invoice.invoice_number} создана. Магазин увидит её в разделе «Мои накладные».")
    await callback.answer()


@router.callback_query(F.data == "mvp_ai_cancel")
async def ai_cancel(callback: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    await callback.message.answer("❌ Создание накладной отменено.")
    await callback.answer()


@router.callback_query(F.data == "mvp_ai_edit")
async def ai_edit(callback: CallbackQuery, state: FSMContext) -> None:
    draft = (await state.get_data()).get("ai_draft", {"items": []})
    rows = [
        [InlineKeyboardButton(text="Поставщика", callback_data="mvp_ai_edit_field:supplier_name")],
        [InlineKeyboardButton(text="Магазин", callback_data="mvp_ai_edit_field:client_name")],
        [InlineKeyboardButton(text="Номер", callback_data="mvp_ai_edit_field:invoice_number")],
        [InlineKeyboardButton(text="Дату", callback_data="mvp_ai_edit_field:invoice_date")],
    ]
    for idx, item in enumerate(draft["items"]):
        title = item["name"]
        rows.append([InlineKeyboardButton(text=f"Название: {title}", callback_data=f"mvp_ai_edit_item:{idx}:name")])
        rows.append(
            [
                InlineKeyboardButton(text="Кол-во", callback_data=f"mvp_ai_edit_item:{idx}:quantity"),
                InlineKeyboardButton(text="Цена", callback_data=f"mvp_ai_edit_item:{idx}:price"),
                InlineKeyboardButton(text="Удалить", callback_data=f"mvp_ai_delete_item:{idx}"),
            ]
        )
    rows.append([InlineKeyboardButton(text="⬅️ Назад", callback_data="mvp_ai_back")])
    await callback.message.answer(
        "Что изменить?",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=rows),
    )
    await callback.answer()


@router.callback_query(F.data == "mvp_ai_back")
async def ai_back(callback: CallbackQuery, state: FSMContext) -> None:
    draft = (await state.get_data()).get("ai_draft")
    await callback.message.answer(_ai_draft_text(draft), reply_markup=ai_keyboard())
    await callback.answer()


@router.callback_query(F.data.startswith("mvp_ai_edit_field:"))
async def ai_edit_field(callback: CallbackQuery, state: FSMContext) -> None:
    await state.update_data(ai_edit_target=callback.data.split(":")[1])
    await state.set_state(MvpState.ai_edit_value)
    await callback.message.answer("Введите новое значение:")
    await callback.answer()


@router.callback_query(F.data.startswith("mvp_ai_edit_item:"))
async def ai_edit_item(callback: CallbackQuery, state: FSMContext) -> None:
    _, idx, field = callback.data.split(":")
    await state.update_data(ai_edit_target=f"items.{idx}.{field}")
    await state.set_state(MvpState.ai_edit_value)
    await callback.message.answer("Введите новое значение:")
    await callback.answer()


@router.message(MvpState.ai_edit_value)
async def ai_edit_value(message: Message, state: FSMContext) -> None:
    data = await state.get_data()
    draft = data["ai_draft"]
    target = data["ai_edit_target"]
    if target.startswith("items."):
        _, idx, field = target.split(".")
        draft["items"][int(idx)][field] = message.text.strip()
    else:
        draft[target] = message.text.strip()
    await state.update_data(ai_draft=draft)
    await state.set_state(None)
    await message.answer(_ai_draft_text(draft), reply_markup=ai_keyboard())


@router.callback_query(F.data.startswith("mvp_ai_delete_item:"))
async def ai_delete_item(callback: CallbackQuery, state: FSMContext) -> None:
    idx = int(callback.data.split(":")[1])
    data = await state.get_data()
    draft = data["ai_draft"]
    if 0 <= idx < len(draft["items"]):
        draft["items"].pop(idx)
    await state.update_data(ai_draft=draft)
    await callback.message.answer(_ai_draft_text(draft), reply_markup=ai_keyboard())
    await callback.answer()


@router.callback_query(F.data == "mvp_ai_add_item")
async def ai_add_item(callback: CallbackQuery, state: FSMContext) -> None:
    await state.set_state(MvpState.ai_add_name)
    await callback.message.answer("Введите название товара:")
    await callback.answer()


@router.message(MvpState.ai_add_name)
async def ai_add_name(message: Message, state: FSMContext) -> None:
    await state.update_data(ai_new_item={"name": message.text.strip()})
    await state.set_state(MvpState.ai_add_qty)
    await message.answer("Введите количество:")


@router.message(MvpState.ai_add_qty)
async def ai_add_qty(message: Message, state: FSMContext) -> None:
    data = await state.get_data()
    item = data["ai_new_item"]
    item["quantity"] = message.text.strip()
    await state.update_data(ai_new_item=item)
    await state.set_state(MvpState.ai_add_price)
    await message.answer("Введите цену:")


@router.message(MvpState.ai_add_price)
async def ai_add_price(message: Message, state: FSMContext) -> None:
    data = await state.get_data()
    draft = data["ai_draft"]
    item = data["ai_new_item"]
    item["price"] = message.text.strip()
    draft["items"].append(item)
    await state.update_data(ai_draft=draft, ai_new_item=None)
    await state.set_state(None)
    await message.answer(_ai_draft_text(draft), reply_markup=ai_keyboard())


@router.message(F.text == "🧾 Создать накладную")
async def create_invoice_hint(message: Message) -> None:
    await message.answer("🧾 Для быстрого демо используйте «🤖 Заполнить накладную через ИИ» или команду /ai_invoice.")


@router.callback_query(F.data.startswith("mvp_edit_items:"))
async def edit_items(callback: CallbackQuery) -> None:
    invoice_id = int(callback.data.split(":")[1])
    async with async_session_maker() as session:
        invoice = await _load_invoice(session, invoice_id)
    rows = [[InlineKeyboardButton(text=f"✏️ {item.product_name}", callback_data=f"mvp_edit_item:{item.id}")] for item in invoice.items]
    rows.append([InlineKeyboardButton(text="➕ Добавить позицию", callback_data=f"mvp_add_item:{invoice.id}")])
    rows.append([InlineKeyboardButton(text="⬅️ Назад", callback_data=f"mvp_invoice:{invoice.id}")])
    await callback.message.answer("✏️ Выберите позицию для редактирования:", reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))
    await callback.answer()


@router.callback_query(F.data.startswith("mvp_edit_item:"))
async def edit_item(callback: CallbackQuery) -> None:
    item_id = int(callback.data.split(":")[1])
    await callback.message.answer(
        "Что изменить?",
        reply_markup=InlineKeyboardMarkup(
            inline_keyboard=[
                [InlineKeyboardButton(text="Название", callback_data=f"mvp_edit_item_field:{item_id}:product_name")],
                [InlineKeyboardButton(text="Количество", callback_data=f"mvp_edit_item_field:{item_id}:expected_quantity")],
                [InlineKeyboardButton(text="Цену", callback_data=f"mvp_edit_item_field:{item_id}:unit_price")],
                [InlineKeyboardButton(text="Удалить позицию", callback_data=f"mvp_delete_item:{item_id}")],
            ]
        ),
    )
    await callback.answer()


@router.callback_query(F.data.startswith("mvp_edit_item_field:"))
async def edit_item_field(callback: CallbackQuery, state: FSMContext) -> None:
    _, item_id, field = callback.data.split(":")
    await state.update_data(edit_item_id=int(item_id), edit_field=field)
    await state.set_state(MvpState.edit_value)
    await callback.message.answer("Введите новое значение:")
    await callback.answer()


@router.message(MvpState.edit_value)
async def save_edit_value(message: Message, state: FSMContext) -> None:
    data = await state.get_data()
    async with async_session_maker() as session:
        item = await _load_item(session, data["edit_item_id"])
        if data["edit_field"] == "product_name":
            item.product_name = message.text.strip()
        elif data["edit_field"] == "expected_quantity":
            item.expected_quantity = _dec(message.text)
        elif data["edit_field"] == "unit_price":
            item.unit_price = _dec(message.text)
        item.expected_total = (Decimal(item.expected_quantity) * Decimal(item.unit_price)).quantize(Decimal("0.01"))
        invoice_id = item.invoice_id
        await _recalculate_invoice_total(session, invoice_id)
        await session.commit()
    await state.clear()
    await message.answer("✅ Позиция обновлена.", reply_markup=back_inline(f"mvp_invoice:{invoice_id}"))


@router.callback_query(F.data.startswith("mvp_delete_item:"))
async def delete_item(callback: CallbackQuery) -> None:
    item_id = int(callback.data.split(":")[1])
    async with async_session_maker() as session:
        item = await _load_item(session, item_id)
        invoice_id = item.invoice_id
        await session.delete(item)
        await _recalculate_invoice_total(session, invoice_id)
        await session.commit()
    await callback.message.answer("✅ Позиция удалена.", reply_markup=back_inline(f"mvp_invoice:{invoice_id}"))
    await callback.answer()


@router.callback_query(F.data.startswith("mvp_add_item:"))
async def add_item_start(callback: CallbackQuery, state: FSMContext) -> None:
    await state.update_data(invoice_id=int(callback.data.split(":")[1]))
    await state.set_state(MvpState.add_item_name)
    await callback.message.answer("Введите название новой позиции:")
    await callback.answer()


@router.message(MvpState.add_item_name)
async def add_item_name(message: Message, state: FSMContext) -> None:
    await state.update_data(new_item={"name": message.text.strip()})
    await state.set_state(MvpState.add_item_qty)
    await message.answer("Введите количество:")


@router.message(MvpState.add_item_qty)
async def add_item_qty(message: Message, state: FSMContext) -> None:
    data = await state.get_data()
    item = data["new_item"]
    item["quantity"] = message.text.strip()
    await state.update_data(new_item=item)
    await state.set_state(MvpState.add_item_price)
    await message.answer("Введите цену:")


@router.message(MvpState.add_item_price)
async def add_item_price(message: Message, state: FSMContext) -> None:
    data = await state.get_data()
    qty = _dec(data["new_item"]["quantity"])
    price = _dec(message.text)
    async with async_session_maker() as session:
        invoice = await _load_invoice(session, data["invoice_id"])
        invoice.items.append(
            InvoiceItem(
                product_name=data["new_item"]["name"],
                expected_quantity=qty,
                unit_price=price,
                expected_total=(qty * price).quantize(Decimal("0.01")),
            )
        )
        await _recalculate_invoice_total(session, invoice.id)
        await session.commit()
    await state.clear()
    await message.answer("✅ Позиция добавлена.", reply_markup=back_inline(f"mvp_invoice:{invoice.id}"))


async def _save_damaged(message: Message, state: FSMContext, comment: str) -> None:
    data = await state.get_data()
    async with async_session_maker() as session:
        item = await _load_item(session, data["item_id"])
        invoice = await _load_invoice(session, item.invoice_id)
        qty = Decimal(data["damaged_qty"])
        amount = (qty * Decimal(item.unit_price)).quantize(Decimal("0.01"))
        await _upsert_acceptance(session, item, Decimal(item.expected_quantity) - qty, AcceptanceStatus.DAMAGED, comment or "Брак")
        await _upsert_discrepancy(
            session,
            invoice,
            item,
            DiscrepancyType.DAMAGED,
            qty,
            qty,
            amount,
            photo_file_id=data.get("photo_file_id"),
            comment=comment or "Брак",
        )
        await session.commit()
    await state.clear()
    await message.answer("✅ Брак сохранён.", reply_markup=back_inline(f"mvp_check_items:{item.invoice_id}"))


async def _demo_invoices(session: AsyncSession) -> list[Invoice]:
    return list(
        await session.scalars(
            select(Invoice)
            .where((Invoice.client_name == DEMO_SHOP) | (Invoice.invoice_number == DEMO_INVOICE_NUMBER))
            .options(selectinload(Invoice.items))
            .order_by(Invoice.created_at.desc())
        )
    )


async def _get_demo_invoice(session: AsyncSession) -> Invoice | None:
    return await session.scalar(
        select(Invoice)
        .where(Invoice.invoice_number == DEMO_INVOICE_NUMBER)
        .options(selectinload(Invoice.items))
    )


async def _load_invoice(session: AsyncSession, invoice_id: int) -> Invoice:
    invoice = await session.scalar(
        select(Invoice).where(Invoice.id == invoice_id).options(selectinload(Invoice.items), selectinload(Invoice.discrepancy_act))
    )
    if invoice is None:
        raise ValueError("Накладная не найдена")
    return invoice


async def _load_item(session: AsyncSession, item_id: int) -> InvoiceItem:
    item = await session.get(InvoiceItem, item_id)
    if item is None:
        raise ValueError("Позиция не найдена")
    return item


async def _load_act(session: AsyncSession, act_id: int) -> DiscrepancyAct:
    act = await session.scalar(
        select(DiscrepancyAct)
        .where(DiscrepancyAct.id == act_id)
        .options(selectinload(DiscrepancyAct.invoice), selectinload(DiscrepancyAct.items))
    )
    if act is None:
        raise ValueError("Акт не найден")
    return act


async def _ensure_act(session: AsyncSession, invoice: Invoice) -> DiscrepancyAct:
    act = await session.scalar(
        select(DiscrepancyAct)
        .where(DiscrepancyAct.invoice_id == invoice.id)
        .options(selectinload(DiscrepancyAct.items), selectinload(DiscrepancyAct.invoice))
    )
    if act:
        return act
    act = DiscrepancyAct(invoice_id=invoice.id, status=DiscrepancyActStatus.CREATED, total_difference_amount=Decimal("0"))
    session.add(act)
    await session.flush()
    await session.refresh(act, ["items", "invoice"])
    return act


async def _upsert_acceptance(
    session: AsyncSession,
    item: InvoiceItem,
    actual_quantity: Decimal,
    status: AcceptanceStatus,
    comment: str | None,
) -> AcceptanceItem:
    row = await session.scalar(
        select(AcceptanceItem).where(AcceptanceItem.invoice_item_id == item.id).order_by(AcceptanceItem.id.desc())
    )
    if row is None:
        row = AcceptanceItem(invoice_item_id=item.id, actual_quantity=actual_quantity, accepted_quantity=actual_quantity, status=status, comment=comment)
        session.add(row)
    else:
        row.actual_quantity = actual_quantity
        row.accepted_quantity = actual_quantity
        row.status = status
        row.comment = comment
    return row


async def _upsert_discrepancy(
    session: AsyncSession,
    invoice: Invoice,
    item: InvoiceItem,
    dtype: DiscrepancyType,
    actual_quantity: Decimal,
    difference_quantity: Decimal,
    difference_amount: Decimal,
    replacement_product_name: str | None = None,
    photo_file_id: str | None = None,
    comment: str | None = None,
) -> DiscrepancyItem:
    act = await _ensure_act(session, invoice)
    row = await session.scalar(
        select(DiscrepancyItem).where(
            DiscrepancyItem.discrepancy_act_id == act.id,
            DiscrepancyItem.invoice_item_id == item.id,
            DiscrepancyItem.type == dtype,
        )
    )
    if row is None:
        row = DiscrepancyItem(discrepancy_act_id=act.id, invoice_item_id=item.id, type=dtype)
        session.add(row)
    row.expected_quantity = item.expected_quantity
    row.actual_quantity = actual_quantity
    row.difference_quantity = difference_quantity
    row.unit_price = item.unit_price
    row.difference_amount = difference_amount
    row.replacement_product_name = replacement_product_name
    row.photo_file_id = photo_file_id
    row.comment = comment
    invoice.status = InvoiceStatus.CHECKING
    await session.flush()
    await _recalculate_act(session, act)
    return row


async def _delete_item_discrepancies(session: AsyncSession, item_id: int) -> None:
    await session.execute(delete(DiscrepancyItem).where(DiscrepancyItem.invoice_item_id == item_id))


async def _recalculate_act(session: AsyncSession, act: DiscrepancyAct) -> None:
    await session.refresh(act, ["items"])
    act.total_difference_amount = sum((Decimal(item.difference_amount or 0) for item in act.items), Decimal("0")).quantize(Decimal("0.01"))


async def _recalculate_invoice_total(session: AsyncSession, invoice_id: int) -> None:
    invoice = await _load_invoice(session, invoice_id)
    invoice.total_amount = sum((Decimal(item.expected_total or 0) for item in invoice.items), Decimal("0")).quantize(Decimal("0.01"))


async def _position_status_text(session: AsyncSession, item: InvoiceItem) -> str:
    acceptance = await session.scalar(
        select(AcceptanceItem).where(AcceptanceItem.invoice_item_id == item.id).order_by(AcceptanceItem.id.desc())
    )
    discrepancy = await _latest_discrepancy(session, item.id)
    actual = "не указано" if acceptance is None else f"{_qty(acceptance.actual_quantity)} шт"
    status = "не проверено" if acceptance is None else _acceptance_ru(acceptance.status)
    comment = (discrepancy.comment if discrepancy and discrepancy.comment else acceptance.comment if acceptance else None) or "нет"
    photo = "прикреплено" if discrepancy and discrepancy.photo_file_id else "нет"
    return (
        f"Товар: {item.product_name}\n"
        f"По накладной: {_qty(item.expected_quantity)} шт\n"
        f"Цена: {_money(item.unit_price)} ₸\n"
        f"Фактически принято: {actual}\n"
        f"Тип расхождения: {discrepancy.type.value if discrepancy else 'нет'}\n"
        f"Статус: {status}\n"
        f"Комментарий: {comment}\n"
        f"Фото: {photo}"
    )


async def _latest_discrepancy(session: AsyncSession, item_id: int) -> DiscrepancyItem | None:
    return await session.scalar(
        select(DiscrepancyItem).where(DiscrepancyItem.invoice_item_id == item_id).order_by(DiscrepancyItem.id.desc())
    )


async def _invoice_card_text(session: AsyncSession, invoice: Invoice) -> str:
    lines = [
        f"🧾 Накладная {invoice.invoice_number}",
        f"Поставщик: {invoice.supplier_name}",
        f"Магазин: {invoice.client_name}",
        f"Статус: {invoice.status.value}",
        f"Сумма по накладной: {_money(invoice.total_amount)} ₸",
        "",
        "Позиции:",
    ]
    for idx, item in enumerate(invoice.items, 1):
        acceptance = await session.scalar(
            select(AcceptanceItem).where(AcceptanceItem.invoice_item_id == item.id).order_by(AcceptanceItem.id.desc())
        )
        actual = "ещё не указано" if acceptance is None else f"{_qty(acceptance.actual_quantity)} шт"
        status = "не проверено" if acceptance is None else _acceptance_ru(acceptance.status)
        lines.append(
            f"{idx}. {item.product_name}\n"
            f"   По накладной: {_qty(item.expected_quantity)} шт × {_money(item.unit_price)} ₸ = {_money(item.expected_total)} ₸\n"
            f"   Фактически: {actual}\n"
            f"   Статус: {status}"
        )
    return "\n".join(lines)


async def _act_text(session: AsyncSession, act: DiscrepancyAct) -> str:
    await session.refresh(act, ["items", "invoice"])
    lines = [
        "⚠️ Акт расхождений",
        f"Накладная: {act.invoice.invoice_number}",
        f"Поставщик: {act.invoice.supplier_name}",
        f"Магазин: {act.invoice.client_name}",
        f"Статус: {act.status.value}",
        "",
        "Расхождения:",
    ]
    for idx, row in enumerate(act.items, 1):
        item = await session.get(InvoiceItem, row.invoice_item_id) if row.invoice_item_id else None
        if row.type == DiscrepancyType.SHORTAGE:
            lines.append(
                f"{idx}. Недостача\n"
                f"   Товар: {item.product_name if item else '-'}\n"
                f"   По накладной: {_qty(row.expected_quantity)} шт\n"
                f"   Фактически: {_qty(row.actual_quantity)} шт\n"
                f"   Разница: {_qty(row.difference_quantity)} шт\n"
                f"   Сумма: {_money(row.difference_amount)} ₸\n"
                f"   Комментарий: {row.comment or '-'}"
            )
        elif row.type == DiscrepancyType.SUBSTITUTION:
            lines.append(
                f"{idx}. Пересорт\n"
                f"   Ожидали: {item.product_name if item else '-'}\n"
                f"   Пришло: {row.replacement_product_name or '-'}\n"
                f"   Количество: {_qty(row.actual_quantity)} шт\n"
                f"   Комментарий: {row.comment or '-'}"
            )
        elif row.type == DiscrepancyType.DAMAGED:
            lines.append(
                f"{idx}. Брак\n"
                f"   Товар: {item.product_name if item else '-'}\n"
                f"   Количество брака: {_qty(row.difference_quantity)} шт\n"
                f"   Сумма: {_money(row.difference_amount)} ₸\n"
                f"   Фото: {'прикреплено' if row.photo_file_id else 'нет'}\n"
                f"   Комментарий: {row.comment or '-'}"
            )
    lines.append(f"\nИтого расхождений: {_money(act.total_difference_amount)} ₸")
    if act.supplier_comment:
        lines.append(f"Комментарий поставщика: {act.supplier_comment}")
    return "\n".join(lines)


def _act_summary(act: DiscrepancyAct) -> str:
    return (
        f"⚠️ Акт по {act.invoice.invoice_number}\n"
        f"Магазин: {act.invoice.client_name}\n"
        f"Сумма расхождения: {_money(act.total_difference_amount)} ₸\n"
        f"Статус: {act.status.value}"
    )


def _invoice_list_text(invoice: Invoice) -> str:
    return (
        f"📦 {invoice.invoice_number}\n"
        f"Поставщик: {invoice.supplier_name}\n"
        f"Статус: {_invoice_status_ru(invoice.status)}\n"
        f"Сумма: {_money(invoice.total_amount)} ₸\n"
        f"Позиций: {len(invoice.items)}"
    )


def _parse_ai_invoice(text: str) -> dict:
    lower = text.lower()
    number_match = re.search(r"накладн\w*\s+([a-zа-я0-9-]+)", lower, re.IGNORECASE)
    date_match = re.search(r"от\s+([0-9]{1,2}\s+[а-яa-z]+|[0-9]{1,2}\.[0-9]{1,2}(?:\.[0-9]{2,4})?)", lower)
    known = {
        "молоко": "Молоко",
        "хлеб": "Хлеб",
        "кола": "Coca-Cola",
        "coca-cola": "Coca-Cola",
        "coca cola": "Coca-Cola",
    }
    items = []
    pattern = re.compile(r"(молоко|хлеб|кола|coca-cola|coca cola)[^\d]{0,30}(\d+(?:[,.]\d+)?)\s*(?:шт|штук|ед)?[^\d]{0,20}(?:по|цена)?\s*(\d+(?:[,.]\d+)?)", re.IGNORECASE)
    for match in pattern.finditer(text):
        name = known.get(match.group(1).lower(), match.group(1).title())
        items.append({"name": name, "quantity": match.group(2).replace(",", "."), "price": match.group(3).replace(",", ".")})
    if not items:
        items = [{"name": "Молоко", "quantity": "20", "price": "450"}]
    return {
        "supplier_name": "ТОО FreshFood Distribution" if "fresh" in lower or "поставщик" in lower else DEMO_SUPPLIER,
        "client_name": DEMO_SHOP if "береке" in lower or "магазин" in lower else DEMO_SHOP,
        "invoice_number": (number_match.group(1).upper() if number_match else f"AI-{date.today():%m%d%H%M}"),
        "invoice_date": (date_match.group(1) if date_match else f"{date.today():%d.%m.%Y}"),
        "items": items,
    }


def _ai_draft_text(draft: dict) -> str:
    total = Decimal("0")
    lines = [
        "🤖 Я распознал накладную:",
        "",
        f"Поставщик: {draft['supplier_name']}",
        f"Магазин: {draft['client_name']}",
        f"Номер: {draft['invoice_number']}",
        f"Дата: {draft['invoice_date']}",
        "",
        "Товары:",
    ]
    for idx, item in enumerate(draft["items"], 1):
        qty = _dec(item["quantity"])
        price = _dec(item["price"])
        amount = (qty * price).quantize(Decimal("0.01"))
        total += amount
        lines.append(f"{idx}. {item['name']} — {_qty(qty)} шт × {_money(price)} ₸ = {_money(amount)} ₸")
    lines.append(f"\nИтого: {_money(total)} ₸")
    return "\n".join(lines)


async def _create_invoice_from_draft(session: AsyncSession, draft: dict) -> Invoice:
    supplier = await _get_or_create_company(session, draft["supplier_name"], CompanyType.SUPPLIER)
    shop = await _get_or_create_company(session, draft["client_name"], CompanyType.CLIENT)
    user = await _get_or_create_demo_user(session, supplier.id)
    invoice = Invoice(
        supplier_company_id=supplier.id,
        client_company_id=shop.id,
        supplier_name=supplier.name,
        client_name=shop.name,
        invoice_number=draft["invoice_number"],
        invoice_date=date.today(),
        status=InvoiceStatus.SHIPPED,
        total_amount=Decimal("0"),
        created_by_user_id=user.id,
    )
    total = Decimal("0")
    for item in draft["items"]:
        qty = _dec(item["quantity"])
        price = _dec(item["price"])
        line_total = (qty * price).quantize(Decimal("0.01"))
        total += line_total
        invoice.items.append(InvoiceItem(product_name=item["name"], expected_quantity=qty, unit_price=price, expected_total=line_total))
    invoice.total_amount = total.quantize(Decimal("0.01"))
    session.add(invoice)
    await session.commit()
    await session.refresh(invoice)
    return invoice


async def _get_or_create_company(session: AsyncSession, name: str, company_type: CompanyType) -> Company:
    company = await session.scalar(select(Company).where(Company.name == name, Company.type == company_type))
    if company:
        return company
    company = Company(name=name, type=company_type)
    session.add(company)
    await session.flush()
    return company


async def _get_or_create_demo_user(session: AsyncSession, company_id: int) -> User:
    user = await session.scalar(select(User).where(User.telegram_id == -1001))
    if user:
        user.company_id = company_id
        return user
    user = User(telegram_id=-1001, username="demo_supplier", full_name="Demo Supplier", role=UserRole.SUPPLIER, company_id=company_id)
    session.add(user)
    await session.flush()
    return user


def _dec(value: str | Decimal) -> Decimal:
    try:
        return Decimal(str(value).replace(",", ".")).quantize(Decimal("0.001"))
    except InvalidOperation as exc:
        raise ValueError("Введите число") from exc


def _money(value: Decimal) -> str:
    return f"{Decimal(value):,.0f}".replace(",", " ")


def _qty(value: Decimal) -> str:
    return format(Decimal(value).normalize(), "f")


def _welcome() -> str:
    return (
        "Smart Acceptance — MVP приёмки накладных.\n"
        "Поставщик создаёт накладную, магазин принимает товар, фиксирует недостачу, пересорт или брак, "
        "а система формирует акт расхождений."
    )


def _invoice_status_ru(status: InvoiceStatus) -> str:
    return {
        InvoiceStatus.INVOICE_CREATED: "Создана",
        InvoiceStatus.SHIPPED: "Отгружено",
        InvoiceStatus.CHECKING: "Проверяется",
        InvoiceStatus.ACCEPTED: "Принято",
        InvoiceStatus.DISCREPANCY_CREATED: "Есть расхождения",
        InvoiceStatus.DISCREPANCY_APPROVED: "Акт принят",
        InvoiceStatus.DISCREPANCY_REJECTED: "Акт отклонён",
    }.get(status, status.value)


def _acceptance_ru(status: AcceptanceStatus) -> str:
    return {
        AcceptanceStatus.NOT_CHECKED: "не проверено",
        AcceptanceStatus.ACCEPTED: "принято",
        AcceptanceStatus.SHORTAGE: "недостача",
        AcceptanceStatus.SUBSTITUTION: "пересорт",
        AcceptanceStatus.DAMAGED: "брак",
        AcceptanceStatus.SURPLUS: "излишек",
    }.get(status, status.value)
