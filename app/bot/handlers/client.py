from datetime import date, datetime
from decimal import Decimal

from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.filters import StateFilter
from aiogram.types import CallbackQuery, Message

from app.bot.keyboards import acceptance_item_keyboard, invoice_list_keyboard, ocr_edit_keyboard, ocr_keyboard
from app.db.models import InvoiceItem
from app.db.session import async_session_maker
from app.enums import InvoiceStatus
from app.services.acceptance_service import (
    accept_full,
    add_damaged,
    add_shortage,
    add_substitution,
    add_surplus,
    finish_without_discrepancies,
)
from app.services.invoice_service import (
    attach_document_to_invoice,
    create_invoice,
    format_invoice,
    get_invoice,
    get_or_create_user,
    list_invoices_by_status,
    mock_ocr_payload,
    money,
    quantity,
    save_document,
)

router = Router()


class OcrEdit(StatesGroup):
    wait_value = State()
    add_name = State()
    add_quantity = State()
    add_price = State()


class Acceptance(StatesGroup):
    shortage_qty = State()
    substitution_name = State()
    substitution_qty = State()
    damaged_qty = State()
    damaged_photo = State()
    surplus_name = State()
    surplus_qty = State()
    surplus_price = State()


@router.message(F.text == "Входящие накладные")
async def incoming(message: Message) -> None:
    async with async_session_maker() as session:
        invoices = await list_invoices_by_status(session, [InvoiceStatus.SHIPPED, InvoiceStatus.RECOGNIZED])
    await message.answer("Входящие накладные:", reply_markup=invoice_list_keyboard(invoices, "client_invoice"))


@router.callback_query(F.data.startswith("client_invoice:"))
async def incoming_open(callback: CallbackQuery) -> None:
    invoice_id = int(callback.data.split(":")[1])
    async with async_session_maker() as session:
        invoice = await get_invoice(session, invoice_id)
    await callback.message.answer(format_invoice(invoice))
    await callback.answer()


@router.message(F.text.in_({"Загрузить фото/PDF накладной", "📸 OCR / Загрузить документ"}))
async def ask_upload(message: Message) -> None:
    await message.answer("📸 Отправьте фото или PDF накладной. Сейчас работает mock OCR для демо.")


@router.message(StateFilter(None), F.photo | F.document)
async def document_uploaded(message: Message, state: FSMContext) -> None:
    if message.photo:
        file_id = message.photo[-1].file_id
        file_type = "photo"
    elif message.document:
        file_id = message.document.file_id
        file_type = "pdf" if (message.document.mime_type or "").lower() == "application/pdf" else "document"
    else:
        return

    payload = mock_ocr_payload()
    async with async_session_maker() as session:
        user = await get_or_create_user(session, message.from_user.id, message.from_user.username, message.from_user.full_name)
        document = await save_document(session, user.id, file_id, file_type, payload)
    await state.update_data(ocr_payload=payload, document_id=document.id)
    await message.answer("📸 Mock OCR распознал:\n\n" + _format_ocr(payload), reply_markup=ocr_keyboard())


@router.callback_query(F.data == "ocr:edit")
async def ocr_edit(callback: CallbackQuery, state: FSMContext) -> None:
    data = await state.get_data()
    await callback.message.answer("Выберите, что исправить:", reply_markup=ocr_edit_keyboard(data["ocr_payload"]["items"]))
    await callback.answer()


@router.callback_query(F.data.startswith("ocr_item:"))
async def ocr_item_edit(callback: CallbackQuery, state: FSMContext) -> None:
    _, idx, field = callback.data.split(":")
    await state.update_data(ocr_edit_idx=int(idx), ocr_edit_field=field)
    await state.set_state(OcrEdit.wait_value)
    field_title = {"name": "название", "quantity": "количество", "price": "цену"}[field]
    await callback.message.answer(f"Введите новое {field_title}:")
    await callback.answer()


@router.message(OcrEdit.wait_value)
async def ocr_save_value(message: Message, state: FSMContext) -> None:
    data = await state.get_data()
    payload = data["ocr_payload"]
    payload["items"][data["ocr_edit_idx"]][data["ocr_edit_field"]] = message.text.strip()
    await state.update_data(ocr_payload=payload)
    await state.set_state(None)
    await message.answer("Изменение сохранено.", reply_markup=ocr_edit_keyboard(payload["items"]))


@router.callback_query(F.data.startswith("ocr_del:"))
async def ocr_delete(callback: CallbackQuery, state: FSMContext) -> None:
    idx = int(callback.data.split(":")[1])
    data = await state.get_data()
    payload = data["ocr_payload"]
    if 0 <= idx < len(payload["items"]):
        payload["items"].pop(idx)
    await state.update_data(ocr_payload=payload)
    await callback.message.answer("Товар удалён.", reply_markup=ocr_edit_keyboard(payload["items"]))
    await callback.answer()


@router.callback_query(F.data == "ocr:add")
async def ocr_add(callback: CallbackQuery, state: FSMContext) -> None:
    await state.set_state(OcrEdit.add_name)
    await callback.message.answer("Введите название нового товара:")
    await callback.answer()


@router.message(OcrEdit.add_name)
async def ocr_add_name(message: Message, state: FSMContext) -> None:
    await state.update_data(new_item={"name": message.text.strip(), "barcode": None})
    await state.set_state(OcrEdit.add_quantity)
    await message.answer("Введите количество:")


@router.message(OcrEdit.add_quantity)
async def ocr_add_qty(message: Message, state: FSMContext) -> None:
    data = await state.get_data()
    item = data["new_item"]
    item["quantity"] = message.text.strip()
    await state.update_data(new_item=item)
    await state.set_state(OcrEdit.add_price)
    await message.answer("Введите цену:")


@router.message(OcrEdit.add_price)
async def ocr_add_price(message: Message, state: FSMContext) -> None:
    data = await state.get_data()
    item = data["new_item"]
    item["price"] = message.text.strip()
    payload = data["ocr_payload"]
    payload["items"].append(item)
    await state.update_data(ocr_payload=payload, new_item=None)
    await state.set_state(None)
    await message.answer("Товар добавлен.", reply_markup=ocr_edit_keyboard(payload["items"]))


@router.callback_query(F.data == "ocr:back")
async def ocr_back(callback: CallbackQuery, state: FSMContext) -> None:
    data = await state.get_data()
    await callback.message.answer("Проверьте данные:\n\n" + _format_ocr(data["ocr_payload"]), reply_markup=ocr_keyboard())
    await callback.answer()


@router.callback_query(F.data == "ocr:confirm")
async def ocr_confirm(callback: CallbackQuery, state: FSMContext) -> None:
    data = await state.get_data()
    payload = data["ocr_payload"]
    async with async_session_maker() as session:
        user = await get_or_create_user(session, callback.from_user.id, callback.from_user.username, callback.from_user.full_name)
        invoice = await create_invoice(
            session,
            user,
            payload.get("client_name") or "Клиент",
            payload["invoice_number"],
            date.fromisoformat(payload["invoice_date"]),
            payload["items"],
            InvoiceStatus.RECOGNIZED,
            supplier_name=payload["supplier_name"],
        )
        await attach_document_to_invoice(session, data["document_id"], invoice.id)
    await state.clear()
    await callback.message.answer("✅ Накладная создана после OCR:\n\n" + format_invoice(invoice))
    await callback.answer()


@router.callback_query(F.data == "ocr:cancel")
async def ocr_cancel(callback: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    await callback.message.answer("❌ OCR отменён.")
    await callback.answer()


@router.message(F.text == "Принять товар")
async def accept_menu(message: Message) -> None:
    async with async_session_maker() as session:
        invoices = await list_invoices_by_status(session, [InvoiceStatus.SHIPPED, InvoiceStatus.RECOGNIZED])
    await message.answer("Выберите накладную для приёмки:", reply_markup=invoice_list_keyboard(invoices, "accept_invoice"))


@router.callback_query(F.data.startswith("accept_invoice:"))
async def accept_invoice(callback: CallbackQuery, state: FSMContext) -> None:
    invoice_id = int(callback.data.split(":")[1])
    async with async_session_maker() as session:
        invoice = await get_invoice(session, invoice_id)
        item_ids = [item.id for item in invoice.items]
    await state.update_data(accept_invoice_id=invoice_id, accept_item_ids=item_ids, accept_pos=0, discrepancies=0)
    await _ask_next_acceptance(callback.message, state)
    await callback.answer()


@router.callback_query(F.data.startswith("accept:full:"))
async def accept_full_cb(callback: CallbackQuery, state: FSMContext) -> None:
    item_id = int(callback.data.split(":")[2])
    async with async_session_maker() as session:
        item = await session.get(InvoiceItem, item_id)
        await accept_full(session, item)
        await session.commit()
    await _advance(callback.message, state)
    await callback.answer()


@router.callback_query(F.data.startswith("accept:shortage:"))
async def shortage_cb(callback: CallbackQuery, state: FSMContext) -> None:
    await state.update_data(current_item_id=int(callback.data.split(":")[2]))
    await state.set_state(Acceptance.shortage_qty)
    await callback.message.answer("Введите фактическое количество:")
    await callback.answer()


@router.message(Acceptance.shortage_qty)
async def shortage_qty(message: Message, state: FSMContext) -> None:
    data = await state.get_data()
    async with async_session_maker() as session:
        invoice = await get_invoice(session, data["accept_invoice_id"])
        item = await session.get(InvoiceItem, data["current_item_id"])
        actual_qty = quantity(message.text)
        await add_shortage(session, invoice, item, actual_qty)
        diff = Decimal(item.expected_quantity) - actual_qty
        amount = (diff * Decimal(item.unit_price)).quantize(Decimal("0.01"))
    await message.answer(
        f"➖ Ожидали {item.expected_quantity:g}, получили {actual_qty:g}. "
        f"Недостача {diff:g} шт. Сумма расхождения {amount:g} ₸"
    )
    await state.update_data(discrepancies=data.get("discrepancies", 0) + 1)
    await _advance(message, state)


@router.callback_query(F.data.startswith("accept:substitution:"))
async def substitution_cb(callback: CallbackQuery, state: FSMContext) -> None:
    await state.update_data(current_item_id=int(callback.data.split(":")[2]))
    await state.set_state(Acceptance.substitution_name)
    await callback.message.answer("Введите название фактически полученного товара:")
    await callback.answer()


@router.message(Acceptance.substitution_name)
async def substitution_name(message: Message, state: FSMContext) -> None:
    await state.update_data(replacement_name=message.text.strip())
    await state.set_state(Acceptance.substitution_qty)
    await message.answer("Введите количество пересорта:")


@router.message(Acceptance.substitution_qty)
async def substitution_qty(message: Message, state: FSMContext) -> None:
    data = await state.get_data()
    async with async_session_maker() as session:
        invoice = await get_invoice(session, data["accept_invoice_id"])
        item = await session.get(InvoiceItem, data["current_item_id"])
        await add_substitution(session, invoice, item, data["replacement_name"], quantity(message.text))
    await state.update_data(discrepancies=data.get("discrepancies", 0) + 1)
    await _advance(message, state)


@router.callback_query(F.data.startswith("accept:damaged:"))
async def damaged_cb(callback: CallbackQuery, state: FSMContext) -> None:
    await state.update_data(current_item_id=int(callback.data.split(":")[2]))
    await state.set_state(Acceptance.damaged_qty)
    await callback.message.answer("Введите количество брака:")
    await callback.answer()


@router.message(Acceptance.damaged_qty)
async def damaged_qty(message: Message, state: FSMContext) -> None:
    await state.update_data(damaged_qty=message.text.strip())
    await state.set_state(Acceptance.damaged_photo)
    await message.answer("Отправьте фото брака или напишите «пропустить»:")


@router.message(Acceptance.damaged_photo, F.photo)
async def damaged_photo(message: Message, state: FSMContext) -> None:
    data = await state.get_data()
    async with async_session_maker() as session:
        invoice = await get_invoice(session, data["accept_invoice_id"])
        item = await session.get(InvoiceItem, data["current_item_id"])
        await add_damaged(session, invoice, item, quantity(data["damaged_qty"]), message.photo[-1].file_id)
    await state.update_data(discrepancies=data.get("discrepancies", 0) + 1)
    await _advance(message, state)


@router.message(Acceptance.damaged_photo, F.text.casefold() == "пропустить")
async def damaged_photo_skip(message: Message, state: FSMContext) -> None:
    data = await state.get_data()
    async with async_session_maker() as session:
        invoice = await get_invoice(session, data["accept_invoice_id"])
        item = await session.get(InvoiceItem, data["current_item_id"])
        await add_damaged(session, invoice, item, quantity(data["damaged_qty"]), "")
    await state.update_data(discrepancies=data.get("discrepancies", 0) + 1)
    await _advance(message, state)


@router.callback_query(F.data.startswith("accept:surplus:"))
async def surplus_cb(callback: CallbackQuery, state: FSMContext) -> None:
    await state.set_state(Acceptance.surplus_name)
    await callback.message.answer("Введите название излишнего товара:")
    await callback.answer()


@router.message(Acceptance.surplus_name)
async def surplus_name(message: Message, state: FSMContext) -> None:
    await state.update_data(surplus_name=message.text.strip())
    await state.set_state(Acceptance.surplus_qty)
    await message.answer("Введите количество излишка:")


@router.message(Acceptance.surplus_qty)
async def surplus_qty(message: Message, state: FSMContext) -> None:
    await state.update_data(surplus_qty=message.text.strip())
    await state.set_state(Acceptance.surplus_price)
    await message.answer("Введите цену или 0, если цены нет:")


@router.message(Acceptance.surplus_price)
async def surplus_price(message: Message, state: FSMContext) -> None:
    data = await state.get_data()
    async with async_session_maker() as session:
        invoice = await get_invoice(session, data["accept_invoice_id"])
        await add_surplus(session, invoice, data["surplus_name"], quantity(data["surplus_qty"]), money(message.text))
    await state.update_data(discrepancies=data.get("discrepancies", 0) + 1)
    await _advance(message, state)


async def _advance(message: Message, state: FSMContext) -> None:
    data = await state.get_data()
    await state.set_state(None)
    await state.update_data(accept_pos=data["accept_pos"] + 1)
    await _ask_next_acceptance(message, state)


async def _ask_next_acceptance(message: Message, state: FSMContext) -> None:
    data = await state.get_data()
    item_ids = data["accept_item_ids"]
    pos = data["accept_pos"]
    if pos >= len(item_ids):
        async with async_session_maker() as session:
            invoice = await get_invoice(session, data["accept_invoice_id"])
            if data.get("discrepancies", 0) == 0:
                await finish_without_discrepancies(session, invoice)
                await message.answer("Приёмка завершена без расхождений. Статус ACCEPTED.")
            else:
                await message.answer("Приёмка завершена. Создан акт расхождений.")
        await state.clear()
        return
    async with async_session_maker() as session:
        item = await session.get(InvoiceItem, item_ids[pos])
    await message.answer(
        f"Позиция {pos + 1}/{len(item_ids)}: {item.product_name}\n"
        f"Ожидается: {item.expected_quantity:g}, цена: {item.unit_price:g}",
        reply_markup=acceptance_item_keyboard(item.id),
    )


def _format_ocr(payload: dict) -> str:
    lines = [
        f"Поставщик: {payload['supplier_name']}",
        f"Номер: {payload['invoice_number']}",
        f"Дата: {datetime.fromisoformat(payload['invoice_date']).date():%d.%m.%Y}",
        "Товары:",
    ]
    total = Decimal("0")
    for idx, item in enumerate(payload["items"], 1):
        line_total = quantity(item["quantity"]) * money(item["price"])
        total += line_total
        lines.append(f"{idx}. {item['name']} · {quantity(item['quantity']):g} x {money(item['price']):g} = {line_total:g}")
    lines.append(f"Итого: {total:g}")
    return "\n".join(lines)
