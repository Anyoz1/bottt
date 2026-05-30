import asyncio
import logging

from aiogram import Bot, Dispatcher
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import BotCommand

from app.bot.handlers import acceptance, agent, client, demo, invoices, mvp, start, supplier, terminal
from app.config import get_settings


async def main() -> None:
    logging.basicConfig(level=logging.INFO)
    settings = get_settings()
    bot = Bot(token=settings.bot_token)
    dp = Dispatcher(storage=MemoryStorage())
    dp.include_router(terminal.router)
    dp.include_router(mvp.router)
    dp.include_router(start.router)
    dp.include_router(demo.router)
    dp.include_router(agent.router)
    dp.include_router(supplier.router)
    dp.include_router(client.router)
    dp.include_router(invoices.router)
    dp.include_router(acceptance.router)
    await bot.set_my_commands(
        [
            BotCommand(command="start", description="главное меню"),
            BotCommand(command="help", description="помощь"),
            BotCommand(command="demo", description="создать демо-накладную"),
            BotCommand(command="store", description="терминал магазина"),
            BotCommand(command="supplier", description="кабинет поставщика"),
            BotCommand(command="agent", description="агент поддержки"),
            BotCommand(command="invoices", description="мои накладные магазина"),
            BotCommand(command="acts", description="акты расхождений"),
            BotCommand(command="ai_invoice", description="заполнить накладную через ИИ"),
            BotCommand(command="reset_role", description="сбросить роль для демо"),
        ]
    )
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
