"""Canonical HMAC-SHA256 signing/verification, gateway allowlist, and bounded TTL nonce cache."""

from __future__ import annotations

import hashlib
import hmac
import json
from collections import OrderedDict
from collections.abc import Callable, Sequence
from datetime import datetime, timezone

from src.security.schemas import (
    SecurityViolation,
    SignedTelemetryEnvelope,
    TelemetryPayload,
    ViolationCode,
    ensure_utc,
)


def canonical_signing_bytes(
    gateway_id: str,
    sent_at_utc: datetime,
    nonce: str,
    payload: TelemetryPayload,
) -> bytes:
    """Serialize envelope metadata + payload deterministically for HMAC-SHA256 signing."""
    canonical_obj = {
        "gateway_id": gateway_id,
        "sent_at_utc": ensure_utc(sent_at_utc).isoformat(),
        "nonce": nonce,
        "reading_timestamp": ensure_utc(payload.reading_timestamp).isoformat(),
        "pressures": {k: float(payload.pressures[k]) for k in sorted(payload.pressures.keys())},
    }
    encoded = json.dumps(
        canonical_obj,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    )
    return encoded.encode("utf-8")


def compute_hmac_hex(
    secret: str,
    gateway_id: str,
    sent_at_utc: datetime,
    nonce: str,
    payload: TelemetryPayload,
) -> str:
    """Compute lowercase hex HMAC-SHA256 digest over canonical envelope bytes."""
    if not secret:
        raise ValueError("HMAC secret must not be empty.")
    msg = canonical_signing_bytes(gateway_id, sent_at_utc, nonce, payload)
    return hmac.new(secret.encode("utf-8"), msg, hashlib.sha256).hexdigest()


def sign_telemetry_envelope(
    secret: str,
    gateway_id: str,
    sent_at_utc: datetime,
    nonce: str,
    payload: TelemetryPayload,
) -> SignedTelemetryEnvelope:
    """Build and HMAC-sign a SignedTelemetryEnvelope."""
    sig = compute_hmac_hex(secret, gateway_id, sent_at_utc, nonce, payload)
    return SignedTelemetryEnvelope(
        gateway_id=gateway_id,
        sent_at_utc=ensure_utc(sent_at_utc),
        nonce=nonce,
        payload=payload,
        signature_hex=sig,
    )


class HmacReplayAuthenticator:
    """Verifies gateway allowlist, wire timestamp skew, HMAC-SHA256 signature, and nonce uniqueness."""

    def __init__(
        self,
        secret: str,
        allowed_gateway_ids: Sequence[str],
        max_skew_seconds: int,
        nonce_ttl_seconds: int,
        nonce_max_cache_size: int,
        now_fn: Callable[[], datetime] | None = None,
    ) -> None:
        if len(secret) < 16:
            raise ValueError("HMAC secret must be at least 16 characters.")
        if not allowed_gateway_ids:
            raise ValueError("allowed_gateway_ids must not be empty.")
        if max_skew_seconds <= 0:
            raise ValueError(f"max_skew_seconds must be > 0, got {max_skew_seconds}")
        if nonce_ttl_seconds < max_skew_seconds:
            raise ValueError("nonce_ttl_seconds must be >= max_skew_seconds.")
        if nonce_max_cache_size < 10:
            raise ValueError(f"nonce_max_cache_size must be >= 10, got {nonce_max_cache_size}")

        self._secret = secret
        self.allowed_gateways: frozenset[str] = frozenset(allowed_gateway_ids)
        self.max_skew_seconds = int(max_skew_seconds)
        self.nonce_ttl_seconds = int(nonce_ttl_seconds)
        self.nonce_max_cache_size = int(nonce_max_cache_size)
        self._now_fn: Callable[[], datetime] = now_fn or (lambda: datetime.now(timezone.utc))
        self._seen_nonces: OrderedDict[tuple[str, str], float] = OrderedDict()

    def current_utc(self) -> datetime:
        return ensure_utc(self._now_fn())

    @property
    def cached_nonce_count(self) -> int:
        return len(self._seen_nonces)

    def _evict_expired(self, now_ts: float) -> None:
        cutoff = now_ts - float(self.nonce_ttl_seconds)
        while self._seen_nonces:
            _, recorded_ts = next(iter(self._seen_nonces.items()))
            if recorded_ts < cutoff:
                self._seen_nonces.popitem(last=False)
            else:
                break

    def verify(self, envelope: SignedTelemetryEnvelope) -> list[SecurityViolation]:
        """Authenticate an envelope; records nonce ONLY after cryptographic HMAC passes."""
        now_dt = self.current_utc()
        now_ts = now_dt.timestamp()
        self._evict_expired(now_ts)

        if envelope.gateway_id not in self.allowed_gateways:
            return [
                SecurityViolation(
                    code=ViolationCode.UNAUTHORIZED_GATEWAY,
                    message=f"Gateway '{envelope.gateway_id}' is not in the authorized allowlist.",
                )
            ]

        sent_dt = ensure_utc(envelope.sent_at_utc)
        skew_s = abs((now_dt - sent_dt).total_seconds())
        if skew_s > float(self.max_skew_seconds):
            return [
                SecurityViolation(
                    code=ViolationCode.TIMESTAMP_SKEW,
                    message=(
                        f"Envelope timestamp skew {skew_s:.1f}s exceeds allowed "
                        f"{self.max_skew_seconds}s window."
                    ),
                )
            ]

        expected_sig = compute_hmac_hex(
            secret=self._secret,
            gateway_id=envelope.gateway_id,
            sent_at_utc=sent_dt,
            nonce=envelope.nonce,
            payload=envelope.payload,
        )
        if not hmac.compare_digest(expected_sig, envelope.signature_hex.lower()):
            return [
                SecurityViolation(
                    code=ViolationCode.INVALID_HMAC,
                    message="HMAC-SHA256 signature verification failed (payload or metadata tampered).",
                )
            ]

        nonce_key = (envelope.gateway_id, envelope.nonce)
        if nonce_key in self._seen_nonces:
            return [
                SecurityViolation(
                    code=ViolationCode.REPLAY_NONCE,
                    message=(
                        f"Duplicate nonce '{envelope.nonce}' from gateway '{envelope.gateway_id}' "
                        "(replay attack blocked)."
                    ),
                )
            ]

        self._seen_nonces[nonce_key] = now_ts
        while len(self._seen_nonces) > self.nonce_max_cache_size:
            self._seen_nonces.popitem(last=False)

        return []
