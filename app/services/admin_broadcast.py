from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import AdminActionLog, OutboxEvent, User


BROADCAST_EVENT_TYPE = "admin_broadcast_message"


@dataclass(slots=True)
class BroadcastCampaign:
    campaign_id: str
    recipients: int


class AdminBroadcastService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def recipient_count(
        self,
        *,
        only_active: bool = False,
    ) -> int:
        query = select(func.count()).select_from(User)

        if only_active:
            query = query.where(User.is_active.is_(True))

        value = await self.session.scalar(query)
        return int(value or 0)

    async def create_campaign(
        self,
        *,
        text: str,
        admin_tg_user_id: int,
        only_active: bool = False,
    ) -> BroadcastCampaign:
        message = text.strip()

        if not message:
            raise ValueError("Текст рассылки пуст.")

        # Telegram text message limit = 4096.
        # Оставляем небольшой запас на будущее.
        if len(message) > 4000:
            raise ValueError(
                "Сообщение слишком длинное. Максимум 4000 символов."
            )

        query = select(User).order_by(User.id)

        if only_active:
            query = query.where(User.is_active.is_(True))

        result = await self.session.execute(query)
        users = list(result.scalars().all())

        if not users:
            raise ValueError("Нет получателей для рассылки.")

        campaign_id = str(uuid.uuid4())

        for user in users:
            self.session.add(
                OutboxEvent(
                    event_type=BROADCAST_EVENT_TYPE,
                    aggregate_id=campaign_id,
                    payload={
                        "tg_user_id": user.tg_user_id,
                        "user_id": user.id,
                        "text": message,
                        "parse_mode": "HTML",
                        "campaign_id": campaign_id,
                        "admin_tg_user_id": admin_tg_user_id,
                    },
                    status="pending",
                )
            )

        self.session.add(
            AdminActionLog(
                admin_tg_user_id=admin_tg_user_id,
                action="broadcast_create",
                target_user_id=None,
                details=(
                    f"campaign_id={campaign_id}; "
                    f"recipients={len(users)}; "
                    f"only_active={only_active}"
                ),
            )
        )

        await self.session.commit()

        return BroadcastCampaign(
            campaign_id=campaign_id,
            recipients=len(users),
        )

    async def get_campaign_stats(
        self,
        campaign_id: str,
    ) -> dict[str, int]:
        result = await self.session.execute(
            select(
                OutboxEvent.status,
                func.count(OutboxEvent.id),
            )
            .where(
                OutboxEvent.event_type == BROADCAST_EVENT_TYPE,
                OutboxEvent.aggregate_id == campaign_id,
            )
            .group_by(OutboxEvent.status)
        )

        counts = {
            str(status): int(count)
            for status, count in result.all()
        }

        total = sum(counts.values())

        return {
            "total": total,
            "pending": counts.get("pending", 0),
            "processing": counts.get("processing", 0),
            "sent": counts.get("sent", 0),
            "blocked": counts.get("blocked", 0),
            "failed": counts.get("failed", 0),
        }

    async def latest_campaign_id(self) -> str | None:
        result = await self.session.execute(
            select(OutboxEvent.aggregate_id)
            .where(
                OutboxEvent.event_type == BROADCAST_EVENT_TYPE
            )
            .order_by(OutboxEvent.created_at.desc())
            .limit(1)
        )

        return result.scalar_one_or_none()
