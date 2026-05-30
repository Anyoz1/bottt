# Invoice Acceptance Bot

MVP Telegram bot для SaaS-сервиса приёмки накладных: сотрудник магазина выбирает магазин, видит только свои накладные, загружает фото/PDF или текст накладной, подтверждает распознавание, принимает товар, фиксирует расхождения и формирует акт для поставщика.

После первого входа бот запоминает роль и организацию Telegram-пользователя. Сотрудник магазина сразу попадает в терминал своего магазина, поставщик — в кабинет поставщика. Для демо-смены роли используйте `/reset_role`.

## Стек

- Python 3.12+
- uv
- aiogram 3
- PostgreSQL
- SQLAlchemy async
- asyncpg
- pydantic-settings
- docker-compose

## Запуск

```bash
cp .env.example .env
nano .env

uv sync
docker compose up -d
uv run python -m app.db.init_db
uv run python -m app.db.seed_demo
uv run python -m app.bot.main
```

PostgreSQL публикуется на `localhost:5433`, чтобы не конфликтовать с локальным `5432`.

## .env

```env
BOT_TOKEN=
DATABASE_URL=postgresql+asyncpg://invoice_user:invoice_password@localhost:5433/invoice_acceptance
AGENT_API_KEY=
AGENT_BASE_URL=
AGENT_MODEL=
```

`BOT_TOKEN`, `DATABASE_URL`, `AGENT_API_KEY` и настройки агента читаются только из `.env`.

## Docker

`docker-compose.yml` использует `pgvector/pgvector:pg16`. `init_db.py` выполняет:

```sql
CREATE EXTENSION IF NOT EXISTS vector;
```

Если extension недоступен, проект не падает: embedding хранится в JSONB fallback.

## Команды бота

- `/start` — главное меню
- `/demo` — создать фейковые данные
- `/store` — терминал магазина
- `/supplier` — кабинет поставщика
- `/invoices` — мои накладные магазина
- `/acts` — акты
- `/ai_invoice` — заполнить накладную текстом
- `/agent` — агент
- `/help` — помощь
- `/reset_role` — сбросить роль и организацию для демо

## Проверочный demo-flow

1. `/demo`
2. `/reset_role`
3. `/start`
4. выбрать `🏪 Я сотрудник магазина`
5. выбрать `Магазин у дома "Береке"`
6. `📦 Мои накладные`
7. открыть `INV-DEMO-001`
8. начать приёмку
9. выбрать `Молоко 3.2%`
10. `➖ Недостача`
11. ввести `17`
12. подтвердить
13. выбрать `Coca-Cola 1L`
14. `🧱 Брак`
15. ввести `2`
16. прикрепить фото или `Пропустить для демо`
17. добавить комментарий
18. сформировать акт
19. отправить поставщику
20. `/reset_role`
21. `/start`
22. выбрать `🚚 Я поставщик`
23. выбрать `ТОО FreshFood Distribution`
24. `⚠️ Входящие акты`
25. открыть акт
26. смотреть фото
27. принять акт

## Mock OCR / AI

Фото/PDF накладной распознаётся mock VLM parser и создаёт preview:

- поставщик
- номер
- дата
- товары
- количество
- цена
- сумма
- confidence

Текстовый parser работает на примере:

```text
Поставщик FreshFood, магазин Береке, накладная 123 от 30 мая. Молоко 20 штук по 450, хлеб 30 штук по 180, кола 24 штуки по 600.
```

## Troubleshooting PostgreSQL

Проверки:

```bash
docker ps
docker compose ps
docker logs invoice_acceptance_postgres
```

Полное пересоздание базы:

```bash
docker compose down -v
docker compose up -d
uv run python -m app.db.init_db
uv run python -m app.db.seed_demo
```
# bottt
