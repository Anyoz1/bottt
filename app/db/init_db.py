import asyncio
import sys

from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from app.db import models  # noqa: F401
from app.db.session import Base, engine


async def init_db() -> None:
    async with engine.connect() as conn:
        try:
            await conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
            await conn.commit()
        except SQLAlchemyError:
            await conn.rollback()
            print("pgvector extension is unavailable; product embeddings will use JSONB fallback.", file=sys.stderr)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)


if __name__ == "__main__":
    try:
        asyncio.run(init_db())
    except (OSError, SQLAlchemyError) as exc:
        print(
            "Database connection failed. Check docker compose status and DATABASE_URL port.",
            file=sys.stderr,
        )
        print(f"Original error: {exc}", file=sys.stderr)
        raise SystemExit(1) from exc
