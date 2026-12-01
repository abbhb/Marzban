"""Owner-scoped projections: list responses never contain bearer tokens."""

from datetime import datetime
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, field_serializer, field_validator

from app.models.mgma import _serialize_utc


class SubscriptionLinkCreate(BaseModel):
    name: str = Field(default="", max_length=80)

    @field_validator("name")
    @classmethod
    def normalize_name(cls, value: str) -> str:
        return value.strip()


class SubscriptionClientResponse(BaseModel):
    id: int
    user_agent: str
    client_name: str
    client_type: Optional[str]
    device_name: Optional[str]
    device_os: Optional[str]
    device_id: Optional[str]
    last_ip: Optional[str]
    first_seen_at: datetime
    last_seen_at: datetime
    request_count: int

    model_config = ConfigDict(from_attributes=True)

    @field_serializer("first_seen_at", "last_seen_at")
    def serialize_datetimes(self, value: datetime) -> str:
        return _serialize_utc(value)


class SubscriptionLinkResponse(BaseModel):
    id: int
    name: str
    issued_at: datetime
    expires_at: Optional[datetime]
    ttl_seconds: int
    status: Literal["active", "expired", "consumed", "unavailable"]
    can_reveal: bool
    clients: list[SubscriptionClientResponse] = Field(default_factory=list)

    @field_serializer("issued_at", "expires_at")
    def serialize_datetimes(self, value: Optional[datetime]) -> Optional[str]:
        return _serialize_utc(value) if value is not None else None


class SubscriptionLinkDetail(SubscriptionLinkResponse):
    url: str
