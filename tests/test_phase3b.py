"""Verification tests for Phase 3b: HMAC auth, replay defense, physical bounds, spoof checks & STRIDE."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import pytest

from src.config import PROJECT_ROOT, get_settings
from src.security.auth import HmacReplayAuthenticator
from src.security.schemas import (
    SignedTelemetryEnvelope,
    TelemetryPayload,
    VerdictStatus,
    ViolationCode,
)
from src.security.tamper_simulator import (
    build_flatline_freeze_sequence,
    build_impossible_spike_attack,
    build_invalid_hmac_attack,
    build_out_of_range_attack,
    build_stale_timestamp_attack,
    build_unauthorized_gateway_attack,
    make_valid_envelope,
)
from src.security.validator import TelemetrySecurityPipeline

TEST_SECRET = "test-secret-key-at-least-16-chars"
TEST_SENSORS = ["n1", "n4", "n31"]
BASE_NOW = datetime(2026, 11, 26, 10, 0, 0, tzinfo=timezone.utc)
BASE_READING_TS = datetime(2019, 1, 1, 0, 0, 0, tzinfo=timezone.utc)
BASE_PRESSURES = {"n1": 30.0, "n4": 35.0, "n31": 40.0}


class _FixedClock:
    def __init__(self, dt: datetime) -> None:
        self.dt = dt

    def __call__(self) -> datetime:
        return self.dt


def _make_pipeline(
    clock: _FixedClock | None = None,
    flatline_window: int = 4,
    max_step: float = 15.0,
) -> tuple[TelemetrySecurityPipeline, _FixedClock]:
    clk = clock or _FixedClock(BASE_NOW)
    auth = HmacReplayAuthenticator(
        secret=TEST_SECRET,
        allowed_gateway_ids=["gw-1", "gw-2"],
        max_skew_seconds=300,
        nonce_ttl_seconds=600,
        nonce_max_cache_size=100,
        now_fn=clk,
    )
    pipe = TelemetrySecurityPipeline(
        authenticator=auth,
        expected_sensor_ids=TEST_SENSORS,
        pressure_min_valid_m=0.0,
        pressure_max_valid_m=120.0,
        max_pressure_step_m=max_step,
        flatline_window_steps=flatline_window,
        flatline_tolerance_m=1e-6,
    )
    return pipe, clk


def test_valid_signed_packet_is_accepted_and_updates_state() -> None:
    pipe, _ = _make_pipeline()
    env = make_valid_envelope(TEST_SECRET, "gw-1", BASE_NOW, "nonce-0001", BASE_READING_TS, BASE_PRESSURES)
    verdict = pipe.evaluate(env)
    assert verdict.status == VerdictStatus.ACCEPTED
    assert verdict.is_accepted is True
    assert verdict.violations == []
    assert pipe.authenticator.cached_nonce_count == 1


def test_tampered_payload_fails_hmac_verification_and_does_not_record_nonce() -> None:
    """Deliberately alter pressure after signing -> REJECTED (INVALID_HMAC) and nonce not cached."""
    pipe, _ = _make_pipeline()
    valid = make_valid_envelope(TEST_SECRET, "gw-1", BASE_NOW, "nonce-tamper-1", BASE_READING_TS, BASE_PRESSURES)
    tampered = build_invalid_hmac_attack(valid, "n1", delta_m=-4.0)

    verdict = pipe.evaluate(tampered)
    assert verdict.status == VerdictStatus.REJECTED
    assert [v.code for v in verdict.violations] == [ViolationCode.INVALID_HMAC]
    # Anti-DoS guarantee: invalid HMAC must NOT pollute the nonce cache
    assert pipe.authenticator.cached_nonce_count == 0
    # Security guarantee: expected signature must never be leaked in error messages
    assert valid.signature_hex not in verdict.violations[0].message


def test_unauthorized_gateway_is_rejected_even_with_valid_secret() -> None:
    pipe, _ = _make_pipeline()
    atk = build_unauthorized_gateway_attack(
        TEST_SECRET, "rogue-gw-99", BASE_NOW, "nonce-rogue-1", BASE_READING_TS, BASE_PRESSURES
    )
    verdict = pipe.evaluate(atk)
    assert verdict.status == VerdictStatus.REJECTED
    assert [v.code for v in verdict.violations] == [ViolationCode.UNAUTHORIZED_GATEWAY]


def test_replayed_nonce_is_rejected_within_ttl() -> None:
    pipe, clk = _make_pipeline()
    env = make_valid_envelope(TEST_SECRET, "gw-1", BASE_NOW, "nonce-replay-1", BASE_READING_TS, BASE_PRESSURES)
    first = pipe.evaluate(env)
    assert first.is_accepted is True

    # Replay 30 seconds later (still inside skew window and TTL) -> MUST be blocked
    clk.dt = BASE_NOW + timedelta(seconds=30)
    second = pipe.evaluate(env)
    assert second.status == VerdictStatus.REJECTED
    assert [v.code for v in second.violations] == [ViolationCode.REPLAY_NONCE]


def test_stale_and_future_timestamps_outside_skew_window_are_rejected() -> None:
    pipe, _ = _make_pipeline()
    stale = build_stale_timestamp_attack(
        TEST_SECRET, "gw-1", BASE_NOW, 305, "nonce-stale-1", BASE_READING_TS, BASE_PRESSURES
    )
    v_stale = pipe.evaluate(stale)
    assert v_stale.status == VerdictStatus.REJECTED
    assert [v.code for v in v_stale.violations] == [ViolationCode.TIMESTAMP_SKEW]

    future = make_valid_envelope(
        TEST_SECRET,
        "gw-1",
        BASE_NOW + timedelta(seconds=305),
        "nonce-future-1",
        BASE_READING_TS,
        BASE_PRESSURES,
    )
    v_future = pipe.evaluate(future)
    assert v_future.status == VerdictStatus.REJECTED
    assert [v.code for v in v_future.violations] == [ViolationCode.TIMESTAMP_SKEW]


def test_unknown_sensor_missing_sensor_and_nan_values_are_rejected() -> None:
    pipe, _ = _make_pipeline()

    # Unknown sensor ID
    bad_unknown = dict(BASE_PRESSURES)
    bad_unknown["n999"] = 45.0
    env_unknown = make_valid_envelope(
        TEST_SECRET, "gw-1", BASE_NOW, "nonce-unk-1", BASE_READING_TS, bad_unknown
    )
    v_unk = pipe.evaluate(env_unknown)
    assert v_unk.status == VerdictStatus.REJECTED
    assert ViolationCode.UNKNOWN_SENSOR in [v.code for v in v_unk.violations]

    # Missing required sensor ID
    bad_missing = {"n1": 30.0, "n4": 35.0}
    env_miss = make_valid_envelope(
        TEST_SECRET, "gw-1", BASE_NOW, "nonce-miss-1", BASE_READING_TS, bad_missing
    )
    v_miss = pipe.evaluate(env_miss)
    assert v_miss.status == VerdictStatus.REJECTED
    assert ViolationCode.MISSING_SENSORS in [v.code for v in v_miss.violations]

    # Non-finite NaN sensor value -> cleanly REJECTED without crashing
    env_nan = SignedTelemetryEnvelope(
        gateway_id="gw-1",
        sent_at_utc=BASE_NOW,
        nonce="nonce-nan-1",
        payload=TelemetryPayload(
            reading_timestamp=BASE_READING_TS,
            pressures={"n1": float("nan"), "n4": 35.0, "n31": 40.0},
        ),
        signature_hex="0" * 64,
    )
    v_nan = pipe.evaluate(env_nan)
    assert v_nan.status == VerdictStatus.REJECTED
    assert [v.code for v in v_nan.violations] == [ViolationCode.NON_FINITE_VALUE]


def test_out_of_range_physical_pressure_is_rejected() -> None:
    pipe, _ = _make_pipeline()
    neg = build_out_of_range_attack(
        TEST_SECRET, "gw-1", BASE_NOW, "nonce-neg-1", BASE_READING_TS, BASE_PRESSURES, "n4", -1.0
    )
    v_neg = pipe.evaluate(neg)
    assert v_neg.status == VerdictStatus.REJECTED
    assert [v.code for v in v_neg.violations] == [ViolationCode.OUT_OF_RANGE_PRESSURE]

    high = build_out_of_range_attack(
        TEST_SECRET, "gw-1", BASE_NOW, "nonce-high-1", BASE_READING_TS, BASE_PRESSURES, "n4", 150.0
    )
    v_high = pipe.evaluate(high)
    assert v_high.status == VerdictStatus.REJECTED
    assert [v.code for v in v_high.violations] == [ViolationCode.OUT_OF_RANGE_PRESSURE]


def test_impossible_pressure_spike_is_flagged_without_poisoning_history() -> None:
    """Spike must be FLAGGED_SPOOF and MUST NOT overwrite trusted state for the next valid reading."""
    pipe, _ = _make_pipeline(max_step=15.0)
    seed = make_valid_envelope(TEST_SECRET, "gw-1", BASE_NOW, "nonce-seed-1", BASE_READING_TS, BASE_PRESSURES)
    assert pipe.evaluate(seed).is_accepted is True

    # +25 m jump on n1 (30 -> 55 m, valid range but impossible 5-min step) -> FLAGGED_SPOOF
    spike = build_impossible_spike_attack(
        TEST_SECRET,
        "gw-1",
        BASE_NOW,
        "nonce-spike-1",
        BASE_READING_TS + timedelta(minutes=5),
        BASE_PRESSURES,
        "n1",
        spike_delta_m=25.0,
    )
    v_spike = pipe.evaluate(spike)
    assert v_spike.status == VerdictStatus.FLAGGED_SPOOF
    assert [v.code for v in v_spike.violations] == [ViolationCode.IMPOSSIBLE_SPIKE]

    # Next legitimate reading at 30.2 m must still compare against 30.0 m (NOT 55.0 m) -> ACCEPTED
    normal_next = {"n1": 30.2, "n4": 35.1, "n31": 39.9}
    env_next = make_valid_envelope(
        TEST_SECRET,
        "gw-1",
        BASE_NOW,
        "nonce-after-spike",
        BASE_READING_TS + timedelta(minutes=10),
        normal_next,
    )
    assert pipe.evaluate(env_next).is_accepted is True


def test_flatline_frozen_sensor_is_flagged_as_spoof_after_window_and_recovers() -> None:
    """Confirm flat-line triggers on exact window step N and recovers once real variation resumes."""
    pipe, clk = _make_pipeline(flatline_window=4)
    seq = build_flatline_freeze_sequence(
        secret=TEST_SECRET,
        gateway_id="gw-1",
        start_sent_utc=BASE_NOW,
        start_reading_ts=BASE_READING_TS,
        frozen_pressures=BASE_PRESSURES,
        target_sensor_id="n31",
        num_steps=4,
    )
    verdicts = []
    for idx, env in enumerate(seq):
        clk.dt = BASE_NOW + timedelta(seconds=idx)
        verdicts.append(pipe.evaluate(env))

    assert [v.status for v in verdicts[:3]] == [VerdictStatus.ACCEPTED] * 3
    assert verdicts[3].status == VerdictStatus.FLAGGED_SPOOF
    assert [v.code for v in verdicts[3].violations] == [ViolationCode.FLATLINE_SENSOR]
    assert verdicts[3].violations[0].sensor_id == "n31"

    # Recovery frame where n31 changes by +0.3 m -> ACCEPTED
    clk.dt = BASE_NOW + timedelta(seconds=5)
    recovered = {"n1": 30.0, "n4": 35.0, "n31": 40.3}
    v_rec = pipe.evaluate(
        make_valid_envelope(
            TEST_SECRET,
            "gw-1",
            clk.dt,
            "nonce-recover-1",
            BASE_READING_TS + timedelta(minutes=25),
            recovered,
        )
    )
    assert v_rec.is_accepted is True


def test_tamper_simulator_all_7_attacks_are_caught() -> None:
    """End-to-end check verifying every attack built by tamper_simulator is caught."""
    pipe, clk = _make_pipeline(flatline_window=4, max_step=15.0)
    seed = make_valid_envelope(TEST_SECRET, "gw-1", BASE_NOW, "sim-seed-1", BASE_READING_TS, BASE_PRESSURES)
    assert pipe.evaluate(seed).is_accepted

    attacks = [
        (
            "invalid_hmac",
            VerdictStatus.REJECTED,
            build_invalid_hmac_attack(
                make_valid_envelope(TEST_SECRET, "gw-1", BASE_NOW, "sim-1", BASE_READING_TS, BASE_PRESSURES),
                "n1",
            ),
        ),
        (
            "unauthorized_gateway",
            VerdictStatus.REJECTED,
            build_unauthorized_gateway_attack(
                TEST_SECRET, "bad-gw", BASE_NOW, "sim-2", BASE_READING_TS, BASE_PRESSURES
            ),
        ),
        (
            "stale_timestamp",
            VerdictStatus.REJECTED,
            build_stale_timestamp_attack(
                TEST_SECRET, "gw-1", BASE_NOW, 400, "sim-3", BASE_READING_TS, BASE_PRESSURES
            ),
        ),
        ("replay_nonce", VerdictStatus.REJECTED, seed),
        (
            "out_of_range_pressure",
            VerdictStatus.REJECTED,
            build_out_of_range_attack(
                TEST_SECRET, "gw-1", BASE_NOW, "sim-5", BASE_READING_TS, BASE_PRESSURES, "n1", 200.0
            ),
        ),
        (
            "impossible_spike",
            VerdictStatus.FLAGGED_SPOOF,
            build_impossible_spike_attack(
                TEST_SECRET, "gw-1", BASE_NOW, "sim-6", BASE_READING_TS, BASE_PRESSURES, "n1", 25.0
            ),
        ),
    ]

    for name, expected_status, env in attacks:
        verdict = pipe.evaluate(env)
        assert verdict.status == expected_status, f"Attack {name} returned {verdict.status}"

    # 7th attack: flat-line freeze
    flat_pipe, flat_clk = _make_pipeline(flatline_window=4)
    seq = build_flatline_freeze_sequence(
        TEST_SECRET, "gw-1", BASE_NOW, BASE_READING_TS, BASE_PRESSURES, "n4", num_steps=4
    )
    last_v = None
    for idx, env in enumerate(seq):
        flat_clk.dt = BASE_NOW + timedelta(seconds=idx)
        last_v = flat_pipe.evaluate(env)
    assert last_v is not None and last_v.status == VerdictStatus.FLAGGED_SPOOF


def test_stride_threat_model_document_covers_all_six_categories() -> None:
    stride_path = PROJECT_ROOT / "docs" / "STRIDE_threat_model.md"
    assert stride_path.is_file(), f"Missing STRIDE threat model at {stride_path}"
    text = stride_path.read_text(encoding="utf-8")
    for required in [
        "Spoofing",
        "Tampering",
        "Repudiation",
        "Information Disclosure",
        "Denial of Service",
        "Elevation of Privilege",
        "Oldsmar",
        "BATADAL",
        "HMAC-SHA256",
    ]:
        assert required in text, f"STRIDE document missing required section/term: {required}"


def test_real_ltown_phase3b_security_report_is_valid() -> None:
    """Confirm run_phase3b produced phase3b_security_report.json with 7/7 attacks caught."""
    settings = get_settings()
    assert settings.phase3b_security_report_path.is_file()
    report = json.loads(settings.phase3b_security_report_path.read_text(encoding="utf-8"))

    audit = report["real_2019_stream_audit"]
    assert audit["sample_steps"] == settings.security_audit_sample_steps
    assert audit["num_sensors"] == settings.expected_pressure_sensors
    assert sum(audit["status_counts"].values()) == settings.security_audit_sample_steps
    assert audit["status_counts"]["REJECTED"] == 0

    suite = report["tamper_attack_suite"]
    assert suite["total_attacks"] == 7
    assert suite["attacks_caught"] == 7
    assert suite["all_caught"] is True
