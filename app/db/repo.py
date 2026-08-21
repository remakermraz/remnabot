"""
Compatibility facade for existing imports.
"""

from app.db.repositories import (
    AuditRepo,
    DeviceRepo,
    OrderRepo,
    OutboxRepo,
    PaymentRepo,
    PlanRepo,
    SubscriptionRepo,
    UserRepo,
)

__all__ = [
    "AuditRepo",
    "DeviceRepo",
    "OrderRepo",
    "OutboxRepo",
    "PaymentRepo",
    "PlanRepo",
    "SubscriptionRepo",
    "UserRepo",
]
