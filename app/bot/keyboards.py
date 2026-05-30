from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup, KeyboardButton, ReplyKeyboardMarkup

from app.db.models import DiscrepancyAct, Invoice


def role_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="🚚 Я поставщик", callback_data="role:supplier")],
            [InlineKeyboardButton(text="🏪 Я магазин", callback_data="role:client")],
            [InlineKeyboardButton(text="📊 Демо-данные", callback_data="demo_seed")],
            [InlineKeyboardButton(text="🤖 Агент", callback_data="menu_agent")],
            [InlineKeyboardButton(text="ℹ️ Помощь", callback_data="menu_help")],
        ]
    )


def universal_menu() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text="🏪 Магазины"), KeyboardButton(text="🚚 Поставщики")],
            [KeyboardButton(text="📦 Накладные"), KeyboardButton(text="✅ Приёмка")],
            [KeyboardButton(text="⚠️ Акты расхождений"), KeyboardButton(text="🧾 Создать накладную")],
            [KeyboardButton(text="📸 OCR / Загрузить документ"), KeyboardButton(text="🔎 Товары / штрихкод")],
            [KeyboardButton(text="🤖 Агент"), KeyboardButton(text="ℹ️ Помощь")],
        ],
        resize_keyboard=True,
    )


def supplier_menu() -> ReplyKeyboardMarkup:
    return universal_menu()


def client_menu() -> ReplyKeyboardMarkup:
    return universal_menu()


def main_menu_for(role: str) -> ReplyKeyboardMarkup:
    return universal_menu()


def back_menu_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="⬅️ Назад в меню", callback_data="back_menu")]])


def invoice_list_keyboard(invoices: list[Invoice], prefix: str) -> InlineKeyboardMarkup:
    rows = []
    for i in invoices[:25]:
        rows.append([InlineKeyboardButton(text=f"📄 {i.invoice_number} · {i.status.value}", callback_data=f"{prefix}:{i.id}")])
    rows.append([InlineKeyboardButton(text="⬅️ Назад в меню", callback_data="back_menu")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def invoice_actions_keyboard(invoice_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="📄 Открыть", callback_data=f"demo_invoice:{invoice_id}"),
                InlineKeyboardButton(text="✅ Принять", callback_data=f"accept_invoice:{invoice_id}"),
            ],
            [
                InlineKeyboardButton(text="⚠️ Создать акт", callback_data=f"create_act:{invoice_id}"),
                InlineKeyboardButton(text="⬅️ Назад", callback_data="list_invoices"),
            ],
        ]
    )


def invoice_detail_keyboard(invoice_id: int, act_id: int | None = None) -> InlineKeyboardMarkup:
    rows = [
        [InlineKeyboardButton(text="✅ Принять полностью", callback_data=f"accept_all:{invoice_id}")],
        [InlineKeyboardButton(text="⚠️ Есть расхождения", callback_data=f"accept_invoice:{invoice_id}")],
        [InlineKeyboardButton(text="✏️ Редактировать позиции", callback_data=f"edit_items:{invoice_id}")],
    ]
    if act_id:
        rows.append([InlineKeyboardButton(text="📄 Акт расхождений", callback_data=f"act:{act_id}")])
    else:
        rows.append([InlineKeyboardButton(text="⚠️ Создать акт", callback_data=f"create_act:{invoice_id}")])
    rows.append([InlineKeyboardButton(text="⬅️ Назад", callback_data="list_invoices")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def ship_keyboard(invoices: list[Invoice]) -> InlineKeyboardMarkup:
    rows = [[InlineKeyboardButton(text=f"Отгрузить #{i.id} {i.invoice_number}", callback_data=f"ship:{i.id}")] for i in invoices[:25]]
    return InlineKeyboardMarkup(inline_keyboard=rows or [[InlineKeyboardButton(text="Нет доступных накладных", callback_data="noop")]])


def ocr_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="✅ Подтвердить", callback_data="ocr:confirm")],
            [InlineKeyboardButton(text="✏️ Исправить", callback_data="ocr:edit")],
            [InlineKeyboardButton(text="❌ Отмена", callback_data="ocr:cancel")],
        ]
    )


def ocr_edit_keyboard(items: list[dict]) -> InlineKeyboardMarkup:
    rows = []
    for idx, item in enumerate(items):
        title = f"{idx + 1}. {item['name']}"
        rows.append([InlineKeyboardButton(text=f"✏️ Название: {title}", callback_data=f"ocr_item:{idx}:name")])
        rows.append(
            [
                InlineKeyboardButton(text="Кол-во", callback_data=f"ocr_item:{idx}:quantity"),
                InlineKeyboardButton(text="Цена", callback_data=f"ocr_item:{idx}:price"),
                InlineKeyboardButton(text="Удалить", callback_data=f"ocr_del:{idx}"),
            ]
        )
    rows.append([InlineKeyboardButton(text="➕ Добавить товар", callback_data="ocr:add")])
    rows.append([InlineKeyboardButton(text="✅ Готово", callback_data="ocr:back")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def acceptance_item_keyboard(item_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="Принято полностью", callback_data=f"accept:full:{item_id}")],
            [InlineKeyboardButton(text="➖ Недостача", callback_data=f"accept:shortage:{item_id}")],
            [InlineKeyboardButton(text="🔁 Пересорт", callback_data=f"accept:substitution:{item_id}")],
            [InlineKeyboardButton(text="🧱 Брак", callback_data=f"accept:damaged:{item_id}")],
            [InlineKeyboardButton(text="➕ Излишек", callback_data=f"accept:surplus:{item_id}")],
        ]
    )


def act_list_keyboard(acts: list[DiscrepancyAct], prefix: str = "act") -> InlineKeyboardMarkup:
    rows = []
    for a in acts[:25]:
        rows.append([InlineKeyboardButton(text=f"⚠️ Акт #{a.id} · {a.invoice.invoice_number} · {a.status.value}", callback_data=f"{prefix}:{a.id}")])
        rows.append(
            [
                InlineKeyboardButton(text="✅ Принять", callback_data=f"act_approve:{a.id}"),
                InlineKeyboardButton(text="❌ Отклонить", callback_data=f"act_reject:{a.id}"),
            ]
        )
    rows.append([InlineKeyboardButton(text="⬅️ Назад в меню", callback_data="back_menu")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def supplier_act_keyboard(act_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="✅ Принять акт", callback_data=f"act_approve:{act_id}"),
                InlineKeyboardButton(text="❌ Отклонить", callback_data=f"act_reject:{act_id}"),
            ]
            ,
            [InlineKeyboardButton(text="⬅️ Назад в меню", callback_data="back_menu")],
        ]
    )


def shop_keyboard(company_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="📄 Открыть магазин", callback_data=f"shop:{company_id}")],
            [InlineKeyboardButton(text="📦 Накладные магазина", callback_data=f"shop_invoices:{company_id}")],
            [InlineKeyboardButton(text="⚠️ Акты магазина", callback_data=f"shop_acts:{company_id}")],
            [InlineKeyboardButton(text="⬅️ Назад в меню", callback_data="back_menu")],
        ]
    )


def shops_list_keyboard(companies: list) -> InlineKeyboardMarkup:
    rows = [[InlineKeyboardButton(text=f"🏪 Открыть: {company.name}", callback_data=f"shop:{company.id}")] for company in companies[:20]]
    rows.append([InlineKeyboardButton(text="⬅️ Назад в меню", callback_data="back_menu")])
    return InlineKeyboardMarkup(inline_keyboard=rows)
