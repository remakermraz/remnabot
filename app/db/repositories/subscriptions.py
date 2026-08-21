from __future__ import annotations

import uuid

from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Subscription


class SubscriptionRepo:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def get(
        self,
        subscription_id: uuid.UUID,
    ) -> Subscription | None:
        return await self.session.get(
            Subscription,
            subscription_id,
        )

    async def get_by_order_id(
        self,
        order_id: uuid.UUID,
    ) -> Subscription | None:
        result = await self.session.execute(
            select(Subscription).where(
                Subscription.order_id == order_id
            )
        )

        return result.scalar_one_or_none()

    async def get_active_for_user(
        self,
        user_id: int,
    ) -> Subscription | None:
        result = await self.session.execute(
            select(Subscription)
            .where(
                Subscription.user_id == user_id,
                Subscription.status.in_(
                    (
                        "active",
                        "grace",
                        "provisioning",
                    )
                ),
            )
            .order_by(
                desc(Subscription.expires_at),
                desc(Subscription.created_at),
            )
            .limit(1)
        )

        return result.scalar_one_or_none()

    async def add(
        self,
        subscription: Subscription,
    ) -> Subscription:
        self.session.add(subscription)
        await self.session.flush()

        return subscription
