"""Pydantic v2 telemetry schemas and structured security verdict models."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum

from pydantic import BaseModel, ConfigDict, Field


def ensure_utc(dt: datetime) -> datetime:
    """Normalize any datetime to timezone-aware UTC."""
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


class VerdictStatus(str, Enum):
    ACCEPTED = "ACCEPTED"
    REJECTED = "REJECTED"
    FLAGGED_SPOOF = "FLAGGED_SPOOF"


class ViolationCode(str, Enum):
    NON_FINITE_VALUE = "NON_FINITE_VALUE"
    UNAUTHORIZED_GATEWAY = "UNAUTHORIZED_GATEWAY"
    TIMESTAMP_SKEW = "TIMESTAMP_SKEW"
    INVALID_HMAC = "INVALID_HMAC"
    REPLAY_NONCE = "REPLAY_NONCE"
    UNKNOWN_SENSOR = "UNKNOWN_SENSOR"
    MISSING_SENSORS = "MISSING_SENSORS"
    OUT_OF_RANGE_PRESSURE = "OUT_OF_RANGE_PRESSURE"
    IMPOSSIBLE_SPIKE = "IMPOSSIBLE_SPIKE"
    FLATLINE_SENSOR = "FLATLINE_SENSOR"


class TelemetryPayload(BaseModel):
    """Sensor reading frame measured on the water distribution network."""

    model_config = ConfigDict(extra="forbid")

    reading_timestamp: datetime
    pressures: dict[str, float] = Field(min_length=1)


class SignedTelemetryEnvelope(BaseModel):
    """Authenticated SCADA telemetry envelope transmitted by an edge gateway or replayer."""

    model_config = ConfigDict(extra="forbid")

    gateway_id: str = Field(min_length=1, max_length=128)
    sent_at_utc: datetime
    nonce: str = Field(min_length=1, max_length=128)
    payload: TelemetryPayload
    signature_hex: str = Field(min_length=64, max_length=64)


class SecurityViolation(BaseModel):
    """Single atomic security or physical-plausibility violation."""

    code: ViolationCode
    message: str
    sensor_id: str | None = None
    observed_value: float | None = None


class SecurityVerdict(BaseModel):
    """Structured audit verdict emitted for every evaluated telemetry envelope."""

    status: VerdictStatus
    gateway_id: str
    nonce: str
    reading_timestamp: datetime
    sent_at_utc: datetime
    evaluated_at_utc: datetime
    violations: list[SecurityViolation] = Field(default_factory=list)

    @property
    def is_accepted(self) -> bool:
        return self.status == VerdictStatus.ACCEPTED
