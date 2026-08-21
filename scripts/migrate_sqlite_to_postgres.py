from __future__ import annotations

import asyncio
from datetime import datetime, timezone

from sqlalchemy import MetaData, Table, select, text
from sqlalchemy.ext.asyncio import create_async_engine

from app.config import settings
from app.db.models import AdminActionLog, Device, User
from app.db.session import SessionLocal


def normalize_datetime(value):
    if value is None:
        return None

    if isinstance(value, str):
        value = datetime.fromisoformat(value.replace("Z", "+00:00"))

    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)

    return value.astimezone(timezone.utc)


async def load_legacy_rows(table_name: str) -> list[dict]:
    if not settings.legacy_sqlite_url:
        raise RuntimeError("LEGACY_SQLITE_URL is not configured")

    engine = create_async_engine(settings.legacy_sqlite_url)
    metadata = MetaData()

    async with engine.connect() as connection:
        def reflect(sync_connection):
            return Table(
                table_name,
                metadata,
                autoload_with=sync_connection,
            )

        table = await connection.run_sync(reflect)
        result = await connection.execute(select(table))
        rows = [dict(row._mapping) for row in result]

    await engine.dispose()
    return rows


async def migrate_users() -> int:
    rows = await load_legacy_rows("users")
    count = 0

    async with SessionLocal() as session:
        async with session.begin():
            for row in rows:
                existing = (
                    await session.execute(
                        select(User).where(User.tg_user_id == row["tg_user_id"])
                    )
                ).scalar_one_or_none()

                if existing:
                    continue

                session.add(
                    User(
                        id=row.get("id"),
                        tg_user_id=row["tg_user_id"],
                        username=row.get("username"),
                        full_name=row.get("full_name"),
                        remnawave_user_id=row.get("remnawave_user_id"),
                        subscription_uuid=row.get("subscription_uuid"),
                        expires_at=normalize_datetime(row.get("expires_at")),
                        traffic_limit_bytes=row.get("traffic_limit_bytes"),
                        device_limit=row.get("device_limit") or 1,
                        is_active=True if row.get("is_active") is None else bool(row.get("is_active")),
                        created_at=normalize_datetime(row.get("created_at"))
                        or datetime.now(timezone.utc),
                        updated_at=normalize_datetime(row.get("updated_at"))
                        or datetime.now(timezone.utc),
                    )
                )
                count += 1

    return count


async def migrate_devices() -> int:
    rows = await load_legacy_rows("devices")
    count = 0

    async with SessionLocal() as session:
        async with session.begin():
            for row in rows:
                existing = (
                    await session.execute(
                        select(Device).where(
                            Device.user_id == row["user_id"],
                            Device.hwid == row["hwid"],
                        )
                    )
                ).scalar_one_or_none()

                if existing:
                    continue

                session.add(
                    Device(
                        id=row.get("id"),
                        user_id=row["user_id"],
                        hwid=row["hwid"],
                        device_name=row.get("device_name"),
                        platform=row.get("platform"),
                        used_bytes=row.get("used_bytes") or 0,
                        last_seen_at=normalize_datetime(row.get("last_seen_at")),
                        created_at=normalize_datetime(row.get("created_at"))
                        or datetime.now(timezone.utc),
                    )
                )
                count += 1

    return count


async def migrate_admin_logs() -> int:
    try:
        rows = await load_legacy_rows("admin_action_logs")
    except Exception:
        return 0

    count = 0

    async with SessionLocal() as session:
        async with session.begin():
            for row in rows:
                if row.get("id") is not None:
                    existing = await session.get(AdminActionLog, row["id"])
                    if existing:
                        continue

                session.add(
                    AdminActionLog(
                        id=row.get("id"),
                        admin_tg_user_id=row["admin_tg_user_id"],
                        action=row["action"],
                        target_user_id=row.get("target_user_id"),
                        details=row.get("details"),
                        created_at=normalize_datetime(row.get("created_at"))
                        or datetime.now(timezone.utc),
                    )
                )
                count += 1

    return count


async def reset_sequences() -> None:
    async with SessionLocal() as session:
        async with session.begin():
            for table_name in ("users", "devices", "admin_action_logs"):
                await session.execute(
                    text(
                        f"""
                        SELECT setval(
                            pg_get_serial_sequence('{table_name}', 'id'),
                            COALESCE((SELECT MAX(id) FROM {table_name}), 1),
                            (SELECT COUNT(*) > 0 FROM {table_name})
                        )
                        """
                    )
                )


async def main() -> None:
    users = await migrate_users()
    devices = await migrate_devices()
    logs = await migrate_admin_logs()
    await reset_sequences()

    print(f"Users migrated: {users}")
    print(f"Devices migrated: {devices}")
    print(f"Admin logs migrated: {logs}")


if __name__ == "__main__":
    asyncio.run(main())
