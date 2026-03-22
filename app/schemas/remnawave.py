from datetime import datetime
from pydantic import BaseModel


class RemnawaveUserSchema(BaseModel):
    id: str
    subscriptionUuid: str | None = None


class RemnawaveDeviceSchema(BaseModel):
    hwid: str
    device_name: str | None = None
    platform: str | None = None
    used_bytes: int = 0
    last_seen_at: datetime | None = None