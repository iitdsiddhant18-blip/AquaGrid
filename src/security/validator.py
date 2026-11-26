"""Layered SCADA ingestion security pipeline: auth, plausibility bounds & stateful spoof checks."""

from __future__ import annotations

import math
from collections import deque
from collections.abc import Callable, Sequence
from datetime import datetime

from src.config import Settings
from src.security.auth import HmacReplayAuthenticator
from src.security.schemas import (
    SecurityVerdict,
    SecurityViolation,
    SignedTelemetryEnvelope,
    VerdictStatus,
    ViolationCode,
    ensure_utc,
)


class TelemetrySecurityPipeline:
    """Validates signed SCADA telemetry envelopes against cryptographic, physical & spoof rules.

    History-poisoning defense: REJECTED packets and IMPOSSIBLE_SPIKE packets never overwrite
    the trusted per-sensor state used to evaluate subsequent readings.
    """

    def __init__(
        self,
        authenticator: HmacReplayAuthenticator,
        expected_sensor_ids: Sequence[str],
        pressure_min_valid_m: float,
        pressure_max_valid_m: float,
        max_pressure_step_m: float,
        flatline_window_steps: int,
        flatline_tolerance_m: float,
        require_all_sensors: bool = True,
        flatline_exempt_sensor_ids: Sequence[str] = (),
    ) -> None:
        if not expected_sensor_ids:
            raise ValueError("expected_sensor_ids must not be empty.")
        if pressure_max_valid_m <= pressure_min_valid_m:
            raise ValueError("pressure_max_valid_m must be > pressure_min_valid_m.")
        if max_pressure_step_m <= 0.0:
            raise ValueError("max_pressure_step_m must be > 0.")
        if flatline_window_steps < 2:
            raise ValueError("flatline_window_steps must be >= 2.")
        if flatline_tolerance_m < 0.0:
            raise ValueError("flatline_tolerance_m must be >= 0.")

        self.authenticator = authenticator
        self.expected_sensors: frozenset[str] = frozenset(expected_sensor_ids)
        self.pressure_min_valid_m = float(pressure_min_valid_m)
        self.pressure_max_valid_m = float(pressure_max_valid_m)
        self.max_pressure_step_m = float(max_pressure_step_m)
        self.flatline_window_steps = int(flatline_window_steps)
        self.flatline_tolerance_m = float(flatline_tolerance_m)
        self.require_all_sensors = bool(require_all_sensors)
        self.flatline_exempt_sensors: frozenset[str] = frozenset(flatline_exempt_sensor_ids)

        self._last_accepted: dict[str, float] = {}
        self._recent_windows: dict[str, deque[float]] = {
            sid: deque(maxlen=self.flatline_window_steps) for sid in self.expected_sensors
        }

    @classmethod
    def from_settings(
        cls,
        settings: Settings,
        expected_sensor_ids: Sequence[str],
        now_fn: Callable[[], datetime] | None = None,
        require_all_sensors: bool = True,
    ) -> TelemetrySecurityPipeline:
        """Construct a fully configured pipeline from Settings with zero hardcoded parameters."""
        auth = HmacReplayAuthenticator(
            secret=settings.scada_hmac_secret,
            allowed_gateway_ids=settings.allowed_gateway_ids_list,
            max_skew_seconds=settings.hmac_max_skew_seconds,
            nonce_ttl_seconds=settings.nonce_ttl_seconds,
            nonce_max_cache_size=settings.nonce_max_cache_size,
            now_fn=now_fn,
        )
        return cls(
            authenticator=auth,
            expected_sensor_ids=expected_sensor_ids,
            pressure_min_valid_m=settings.pressure_min_valid_m,
            pressure_max_valid_m=settings.pressure_max_valid_m,
            max_pressure_step_m=settings.max_pressure_step_m,
            flatline_window_steps=settings.flatline_window_steps,
            flatline_tolerance_m=settings.flatline_tolerance_m,
            require_all_sensors=require_all_sensors,
            flatline_exempt_sensor_ids=settings.flatline_exempt_sensor_ids_list,
        )

    @property
    def last_accepted_pressures(self) -> dict[str, float]:
        """Return a shallow copy of the most recently accepted per-sensor pressure readings."""
        return dict(self._last_accepted)

    def reset_sensor_state(self) -> None:
        """Clear stateful per-sensor history (useful when starting a fresh replay stream)."""
        self._last_accepted.clear()
        for dq in self._recent_windows.values():
            dq.clear()

    def _build_verdict(
        self,
        envelope: SignedTelemetryEnvelope,
        status: VerdictStatus,
        violations: list[SecurityViolation],
    ) -> SecurityVerdict:
        return SecurityVerdict(
            status=status,
            gateway_id=envelope.gateway_id,
            nonce=envelope.nonce,
            reading_timestamp=ensure_utc(envelope.payload.reading_timestamp),
            sent_at_utc=ensure_utc(envelope.sent_at_utc),
            evaluated_at_utc=self.authenticator.current_utc(),
            violations=violations,
        )

    def evaluate(self, envelope: SignedTelemetryEnvelope) -> SecurityVerdict:
        """Run layered security checks on an incoming signed telemetry envelope."""
        pressures = envelope.payload.pressures

        # Layer 1: Finite float guard (must run before canonical JSON HMAC serialization)
        non_finite: list[SecurityViolation] = []
        for sid, val in sorted(pressures.items()):
            if not math.isfinite(float(val)):
                non_finite.append(
                    SecurityViolation(
                        code=ViolationCode.NON_FINITE_VALUE,
                        message=f"Sensor '{sid}' reported non-finite pressure value: {val!r}.",
                        sensor_id=sid,
                    )
                )
        if non_finite:
            return self._build_verdict(envelope, VerdictStatus.REJECTED, non_finite)

        # Layer 2: Cryptographic HMAC-SHA256 authentication, gateway allowlist & replay protection
        auth_violations = self.authenticator.verify(envelope)
        if auth_violations:
            return self._build_verdict(envelope, VerdictStatus.REJECTED, auth_violations)

        # Layer 3: Sensor registry & physical plausibility bounds
        schema_violations: list[SecurityViolation] = []
        incoming_keys = set(pressures.keys())
        unknown = sorted(incoming_keys - self.expected_sensors)
        for sid in unknown:
            schema_violations.append(
                SecurityViolation(
                    code=ViolationCode.UNKNOWN_SENSOR,
                    message=f"Unregistered sensor ID '{sid}' rejected.",
                    sensor_id=sid,
                )
            )

        if self.require_all_sensors:
            missing = sorted(self.expected_sensors - incoming_keys)
            if missing:
                schema_violations.append(
                    SecurityViolation(
                        code=ViolationCode.MISSING_SENSORS,
                        message=f"Missing {len(missing)} required sensor(s): {missing[:5]}.",
                    )
                )

        for sid in sorted(incoming_keys & self.expected_sensors):
            val = float(pressures[sid])
            if val < self.pressure_min_valid_m or val > self.pressure_max_valid_m:
                schema_violations.append(
                    SecurityViolation(
                        code=ViolationCode.OUT_OF_RANGE_PRESSURE,
                        message=(
                            f"Sensor '{sid}' pressure {val:.3f} m outside valid physical bounds "
                            f"[{self.pressure_min_valid_m}, {self.pressure_max_valid_m}] m."
                        ),
                        sensor_id=sid,
                        observed_value=val,
                    )
                )

        if schema_violations:
            return self._build_verdict(envelope, VerdictStatus.REJECTED, schema_violations)

        # Layer 4: Stateful spoof detection (impossible step spikes & flat-line/frozen sensors)
        spoof_violations: list[SecurityViolation] = []
        has_spike = False

        for sid in sorted(pressures.keys()):
            val = float(pressures[sid])
            prev = self._last_accepted.get(sid)
            if prev is not None:
                delta = abs(val - prev)
                if delta > self.max_pressure_step_m:
                    has_spike = True
                    spoof_violations.append(
                        SecurityViolation(
                            code=ViolationCode.IMPOSSIBLE_SPIKE,
                            message=(
                                f"Sensor '{sid}' jumped by {delta:.3f} m in one step "
                                f"({prev:.3f} -> {val:.3f} m; max allowed {self.max_pressure_step_m} m)."
                            ),
                            sensor_id=sid,
                            observed_value=val,
                        )
                    )

        if not has_spike:
            for sid in sorted(pressures.keys()):
                if sid in self.flatline_exempt_sensors:
                    continue
                val = float(pressures[sid])
                dq = self._recent_windows[sid]
                if len(dq) >= self.flatline_window_steps - 1:
                    tail = list(dq)[-(self.flatline_window_steps - 1) :]
                    candidate = tail + [val]
                    ptp = max(candidate) - min(candidate)
                    if ptp <= self.flatline_tolerance_m:
                        spoof_violations.append(
                            SecurityViolation(
                                code=ViolationCode.FLATLINE_SENSOR,
                                message=(
                                    f"Sensor '{sid}' appears frozen/flat-lined at {val:.4f} m "
                                    f"for {self.flatline_window_steps} consecutive steps "
                                    f"(range {ptp:.2e} <= {self.flatline_tolerance_m:.2e})."
                                ),
                                sensor_id=sid,
                                observed_value=val,
                            )
                        )

        if spoof_violations:
            return self._build_verdict(envelope, VerdictStatus.FLAGGED_SPOOF, spoof_violations)

        # Only ACCEPTED readings advance trusted sensor state (prevents history poisoning)
        for sid, raw_val in pressures.items():
            val = float(raw_val)
            self._last_accepted[sid] = val
            self._recent_windows[sid].append(val)

        return self._build_verdict(envelope, VerdictStatus.ACCEPTED, [])
