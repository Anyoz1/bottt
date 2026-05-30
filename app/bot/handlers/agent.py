from aiogram import F, Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, Message

from app.db.session import async_session_maker
from app.services.agent_service import answer_agent_question

router = Router()


class AgentMode(StatesGroup):
    question = State()


AGENT_INTRO = (
    "🤖 Агент поддержки\n"
    "Можешь спросить:\n"
    "— как создать накладную?\n"
    "— как принять товар?\n"
    "— что есть в базе?\n"
    "— покажи накладные\n"
    "— покажи акты\n"
    "— какие магазины есть?\n"
    "— какие поставщики есть?\n"
    "— как добавить недостачу?\n"
    "— как зафиксировать пересорт?\n"
    "— как работает OCR?\n\n"
    "Для выхода напишите «выход»."
)


@router.message(Command("agent"))
@router.message(F.text.in_({"Агент поддержки", "🤖 Агент"}))
async def agent_start(message: Message, state: FSMContext) -> None:
    await state.set_state(AgentMode.question)
    await message.answer(AGENT_INTRO)


@router.callback_query(F.data == "menu_agent")
async def agent_start_cb(callback: CallbackQuery, state: FSMContext) -> None:
    await state.set_state(AgentMode.question)
    await callback.message.answer(AGENT_INTRO)
    await callback.answer()


@router.message(AgentMode.question)
async def agent_question(message: Message, state: FSMContext) -> None:
    if message.text.lower().strip() in {"выход", "назад", "стоп"}:
        await state.clear()
        await message.answer("✅ Режим агента закрыт.")
        return
    async with async_session_maker() as session:
        answer = await answer_agent_question(session, message.text)
    await message.answer(answer)
