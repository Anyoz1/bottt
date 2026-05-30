from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import AppUser, Organization


async def get_current_user(session: AsyncSession, telegram_id: int) -> AppUser | None:
    return await session.scalar(select(AppUser).where(AppUser.telegram_id == telegram_id))


async def get_or_create_telegram_user(
    session: AsyncSession,
    telegram_id: int,
    full_name: str | None,
) -> AppUser:
    user = await get_current_user(session, telegram_id)
    if user:
        if full_name:
            user.full_name = full_name
        return user
    user = AppUser(telegram_id=telegram_id, role="unbound", full_name=full_name or "Telegram user")
    session.add(user)
    await session.flush()
    return user


async def bind_user_to_organization(
    session: AsyncSession,
    telegram_id: int,
    full_name: str | None,
    organization_id: UUID,
    role: str,
) -> AppUser:
    user = await get_or_create_telegram_user(session, telegram_id, full_name)
    user.organization_id = organization_id
    user.role = role
    await session.flush()
    return user


async def get_user_role_context(session: AsyncSession, telegram_id: int) -> tuple[AppUser | None, Organization | None]:
    user = await get_current_user(session, telegram_id)
    if not user or not user.organization_id or user.role not in {"store", "distributor"}:
        return user, None
    organization = await session.get(Organization, user.organization_id)
    return user, organization


async def reset_user_role(session: AsyncSession, telegram_id: int) -> None:
    user = await get_current_user(session, telegram_id)
    if not user:
        return
    user.organization_id = None
    user.role = "unbound"
    await session.flush()
