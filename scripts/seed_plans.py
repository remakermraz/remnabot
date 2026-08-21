import asyncio

from sqlalchemy import select

from app.db.models import Plan
from app.db.session import SessionLocal


PLANS = [
    {
        "code": "basic_30",
        "name": "Базовая",
        "description": "Подписка на 30 дней",
        "price": 15000,
        "currency": "RUB",
        "duration_days": 30,
        "device_limit": 3,
        "traffic_limit_bytes": None,
        "sort_order": 10,
    },
    {
        "code": "basic_60",
        "name": "Базовая",
        "description": "Подписка на 60 дней",
        "price": 29000,
        "currency": "RUB",
        "duration_days": 60,
        "device_limit": 3,
        "traffic_limit_bytes": None,
        "sort_order": 20,
    },
]


async def main() -> None:
    async with SessionLocal() as session:
        async with session.begin():
            for values in PLANS:
                existing = (
                    await session.execute(
                        select(Plan).where(Plan.code == values["code"])
                    )
                ).scalar_one_or_none()

                if existing:
                    for key, value in values.items():
                        setattr(existing, key, value)
                else:
                    session.add(Plan(**values))

    print("Plans seeded.")


if __name__ == "__main__":
    asyncio.run(main())
