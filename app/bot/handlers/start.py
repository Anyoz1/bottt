from aiogram import F, Router
from aiogram.filters import CommandStart
from aiogram.types import CallbackQuery, Message

from app.bot.handlers.demo import welcome_text
from app.bot.keyboards import main_menu_for, role_keyboard, universal_menu
from app.db.session import async_session_maker
from app.enums import UserRole
from app.services.invoice_service import get_or_create_user

router = Router()


@router.message(CommandStart())
async def start(message: Message) -> None:
    await message.answer(welcome_text(), reply_markup=role_keyboard())
    await message.answer("Главное меню. Выберите раздел:", reply_markup=universal_menu())


@router.callback_query(F.data.startswith("role:"))
async def choose_role(callback: CallbackQuery) -> None:
    role = UserRole.SUPPLIER if callback.data.endswith("supplier") else UserRole.CLIENT
    async with async_session_maker() as session:
        user = await get_or_create_user(
            session,
            callback.from_user.id,
            callback.from_user.username,
            callback.from_user.full_name,
            role,
        )
    await callback.message.answer("✅ Роль сохранена. Главное меню:", reply_markup=main_menu_for(user.role.value))
    await callback.answer()


@router.callback_query(F.data == "noop")
async def noop(callback: CallbackQuery) -> None:
    await callback.answer()
