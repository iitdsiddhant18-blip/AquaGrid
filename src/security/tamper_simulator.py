"""Deterministic SCADA attack generator for security testing and live Review 2 tampering demos."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from src.security.auth import sign_telemetry_envelope
from src.security.schemas import SignedTelemetryEnvelope, TelemetryPayload, ensure_utc


def make_valid_envelope(
    secret: str,
    gateway_id: str,
    sent_at_utc: datetime,
    nonce: str,
    reading_timestamp: datetime,
    pressures: dict[str, float],
) -> SignedTelemetryEnvelope:
    """Create a legitimately signed telemetry envelope."""
    payload = TelemetryPayload(
        reading_timestamp=ensure_utc(reading_timestamp),
        pressures={k: float(v) for k, v in pressures.items()},
    )
    return sign_telemetry_envelope(
        secret=secret,
        gateway_id=gateway_id,
        sent_at_utc=ensure_utc(sent_at_utc),
        nonce=nonce,
        payload=payload,
    )


def build_invalid_hmac_attack(
    valid_envelope: SignedTelemetryEnvelope,
    target_sensor_id: str,
    delta_m: float = -5.0,
) -> SignedTelemetryEnvelope:
    """Tamper with a sensor pressure value AFTER signing without updating the HMAC signature."""
    tampered_pressures = dict(valid_envelope.payload.pressures)
    tampered_pressures[target_sensor_id] = float(tampered_pressures[target_sensor_id]) + delta_m
    return valid_envelope.model_copy(
        update={
            "payload": TelemetryPayload(
                reading_timestamp=valid_envelope.payload.reading_timestamp,
                pressures=tampered_pressures,
            )
        }
    )


def build_unauthorized_gateway_attack(
    secret: str,
    rogue_gateway_id: str,
    sent_at_utc: datetime,
    nonce: str,
    reading_timestamp: datetime,
    pressures: dict[str, float],
) -> SignedTelemetryEnvelope:
    """Sign a packet with a rogue gateway ID not present in ALLOWED_GATEWAY_IDS."""
    return make_valid_envelope(
        secret=secret,
        gateway_id=rogue_gateway_id,
        sent_at_utc=sent_at_utc,
        nonce=nonce,
        reading_timestamp=reading_timestamp,
        pressures=pressures,
    )


def build_stale_timestamp_attack(
    secret: str,
    gateway_id: str,
    now_utc: datetime,
    skew_seconds_over_limit: int,
    nonce: str,
    reading_timestamp: datetime,
    pressures: dict[str, float],
) -> SignedTelemetryEnvelope:
    """Sign a packet whose wire timestamp is older than the allowed skew window."""
    stale_sent = ensure_utc(now_utc) - timedelta(seconds=skew_seconds_over_limit)
    return make_valid_envelope(
        secret=secret,
        gateway_id=gateway_id,
        sent_at_utc=stale_sent,
        nonce=nonce,
        reading_timestamp=reading_timestamp,
        pressures=pressures,
    )


def build_out_of_range_attack(
    secret: str,
    gateway_id: str,
    sent_at_utc: datetime,
    nonce: str,
    reading_timestamp: datetime,
    pressures: dict[str, float],
    target_sensor_id: str,
    impossible_pressure_m: float,
) -> SignedTelemetryEnvelope:
    """Authenticated gateway injects a physically impossible pressure (e.g. negative or > 120 m)."""
    modified = dict(pressures)
    modified[target_sensor_id] = float(impossible_pressure_m)
    return make_valid_envelope(
        secret=secret,
        gateway_id=gateway_id,
        sent_at_utc=sent_at_utc,
        nonce=nonce,
        reading_timestamp=reading_timestamp,
        pressures=modified,
    )


def build_impossible_spike_attack(
    secret: str,
    gateway_id: str,
    sent_at_utc: datetime,
    nonce: str,
    reading_timestamp: datetime,
    baseline_pressures: dict[str, float],
    target_sensor_id: str,
    spike_delta_m: float,
) -> SignedTelemetryEnvelope:
    """Authenticated gateway injects an abrupt single-step pressure jump exceeding MAX_PRESSURE_STEP_M."""
    modified = dict(baseline_pressures)
    modified[target_sensor_id] = float(modified[target_sensor_id]) + float(spike_delta_m)
    return make_valid_envelope(
        secret=secret,
        gateway_id=gateway_id,
        sent_at_utc=sent_at_utc,
        nonce=nonce,
        reading_timestamp=reading_timestamp,
        pressures=modified,
    )


def build_flatline_freeze_sequence(
    secret: str,
    gateway_id: str,
    start_sent_utc: datetime,
    start_reading_ts: datetime,
    frozen_pressures: dict[str, float],
    target_sensor_id: str,
    num_steps: int,
    step_minutes: int = 5,
    nonce_prefix: str = "flatline-attack",
) -> list[SignedTelemetryEnvelope]:
    """Generate a sequence where target_sensor_id stays frozen while other sensors vary slightly."""
    envelopes: list[SignedTelemetryEnvelope] = []
    base_sent = ensure_utc(start_sent_utc)
    base_read = ensure_utc(start_reading_ts)

    for i in range(num_steps):
        frame = {}
        for sid, val in frozen_pressures.items():
            if sid == target_sensor_id:
                frame[sid] = float(val)
            else:
                # Subtle realistic variation on non-frozen sensors so only target_sensor_id flags
                frame[sid] = float(val) + (0.05 if i % 2 == 0 else -0.05)
        envelopes.append(
            make_valid_envelope(
                secret=secret,
                gateway_id=gateway_id,
                sent_at_utc=base_sent + timedelta(seconds=i),
                nonce=f"{nonce_prefix}-{i:04d}",
                reading_timestamp=base_read + timedelta(minutes=i * step_minutes),
                pressures=frame,
            )
        )
    return envelopes


def describe_attack_scenarios() -> list[dict[str, Any]]:
    """Return metadata for the 7 supported tampering scenarios (used by Phase 4/5 demo APIs)."""
    return [
        {"id": "invalid_hmac", "stride": "Tampering", "expected_status": "REJECTED"},
        {"id": "unauthorized_gateway", "stride": "Spoofing", "expected_status": "REJECTED"},
        {"id": "stale_timestamp", "stride": "Spoofing / Replay", "expected_status": "REJECTED"},
        {"id": "replay_nonce", "stride": "Spoofing / Replay", "expected_status": "REJECTED"},
        {"id": "out_of_range_pressure", "stride": "Tampering", "expected_status": "REJECTED"},
        {"id": "impossible_spike", "stride": "Tampering / Spoofing", "expected_status": "FLAGGED_SPOOF"},
        {"id": "flatline_freeze", "stride": "Spoofing / Evasion", "expected_status": "FLAGGED_SPOOF"},
    ]
