"""CLI audit for Phase 3b: validate 1 week of real 2019 SCADA + verify all 7 tamper attacks."""

from __future__ import annotations

import json
import sys
import time
from datetime import datetime, timedelta, timezone
from typing import Any

import pandas as pd

from src.config import Settings, get_settings
from src.security.schemas import VerdictStatus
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


class _MutableClock:
    def __init__(self, initial_utc: datetime) -> None:
        self.now = initial_utc

    def __call__(self) -> datetime:
        return self.now


def run_phase3b_audit(settings: Settings | None = None) -> dict[str, Any]:
    """Audit real 2019 SCADA pressure stream and all 7 tampering attacks through the security pipeline."""
    cfg = settings or get_settings()
    t0 = time.perf_counter()

    p2019 = pd.read_parquet(cfg.processed_dir_path / "scada_2019_pressures.parquet")
    sensor_ids = list(p2019.columns)
    sample_n = min(cfg.security_audit_sample_steps, len(p2019))
    sample_df = p2019.iloc[:sample_n]

    clock = _MutableClock(datetime(2026, 11, 26, 0, 0, 0, tzinfo=timezone.utc))
    pipeline = TelemetrySecurityPipeline.from_settings(
        settings=cfg,
        expected_sensor_ids=sensor_ids,
        now_fn=clock,
    )
    gateway = cfg.allowed_gateway_ids_list[0]

    # 1. Clean stream audit on real 2019 BattLeDIM readings
    status_counts = {s.value: 0 for s in VerdictStatus}
    flagged_sensors: dict[str, int] = {}
    violation_counts: dict[str, int] = {}

    for step_idx, (ts, row) in enumerate(sample_df.iterrows()):
        clock.now = datetime(2026, 11, 26, 0, 0, 0, tzinfo=timezone.utc) + timedelta(
            seconds=step_idx * 5
        )
        env = make_valid_envelope(
            secret=cfg.scada_hmac_secret,
            gateway_id=gateway,
            sent_at_utc=clock.now,
            nonce=f"real2019-{step_idx:06d}",
            reading_timestamp=pd.Timestamp(ts).to_pydatetime(),
            pressures={col: float(row[col]) for col in sensor_ids},
        )
        verdict = pipeline.evaluate(env)
        status_counts[verdict.status.value] += 1
        for v in verdict.violations:
            violation_counts[v.code.value] = violation_counts.get(v.code.value, 0) + 1
            if v.sensor_id:
                flagged_sensors[v.sensor_id] = flagged_sensors.get(v.sensor_id, 0) + 1

    # 2. Deliberate 7-attack tampering suite (fresh pipeline seeded with one real frame)
    atk_clock = _MutableClock(datetime(2026, 11, 26, 12, 0, 0, tzinfo=timezone.utc))
    atk_pipe = TelemetrySecurityPipeline.from_settings(
        settings=cfg,
        expected_sensor_ids=sensor_ids,
        now_fn=atk_clock,
    )
    base_ts = pd.Timestamp(sample_df.index[0]).to_pydatetime()
    base_pressures = {col: float(sample_df.iloc[0][col]) for col in sensor_ids}
    target_sensor = sensor_ids[0]

    seed_env = make_valid_envelope(
        secret=cfg.scada_hmac_secret,
        gateway_id=gateway,
        sent_at_utc=atk_clock.now,
        nonce="seed-frame-0001",
        reading_timestamp=base_ts,
        pressures=base_pressures,
    )
    seed_verdict = atk_pipe.evaluate(seed_env)
    if not seed_verdict.is_accepted:
        raise RuntimeError(f"Seed frame unexpectedly failed: {seed_verdict.model_dump()}")

    attack_results: list[dict[str, Any]] = []

    def _record(name: str, expected_status: str, verdict_obj: Any) -> None:
        codes = [v.code.value for v in verdict_obj.violations]
        attack_results.append(
            {
                "attack": name,
                "expected_status": expected_status,
                "actual_status": verdict_obj.status.value,
                "caught": verdict_obj.status.value == expected_status,
                "violation_codes": codes,
            }
        )

    # Attack 1: Invalid HMAC (tampered reading after signing)
    valid_next = make_valid_envelope(
        secret=cfg.scada_hmac_secret,
        gateway_id=gateway,
        sent_at_utc=atk_clock.now,
        nonce="atk-hmac-0001",
        reading_timestamp=base_ts + timedelta(minutes=5),
        pressures=base_pressures,
    )
    _record("invalid_hmac", "REJECTED", atk_pipe.evaluate(build_invalid_hmac_attack(valid_next, target_sensor)))

    # Attack 2: Unauthorized gateway
    _record(
        "unauthorized_gateway",
        "REJECTED",
        atk_pipe.evaluate(
            build_unauthorized_gateway_attack(
                cfg.scada_hmac_secret,
                "rogue-scada-99",
                atk_clock.now,
                "atk-unauth-0001",
                base_ts + timedelta(minutes=10),
                base_pressures,
            )
        ),
    )

    # Attack 3: Stale timestamp beyond HMAC_MAX_SKEW_SECONDS
    _record(
        "stale_timestamp",
        "REJECTED",
        atk_pipe.evaluate(
            build_stale_timestamp_attack(
                cfg.scada_hmac_secret,
                gateway,
                atk_clock.now,
                cfg.hmac_max_skew_seconds + 60,
                "atk-stale-0001",
                base_ts + timedelta(minutes=15),
                base_pressures,
            )
        ),
    )

    # Attack 4: Exact replay of seed_env (duplicate nonce)
    _record("replay_nonce", "REJECTED", atk_pipe.evaluate(seed_env))

    # Attack 5: Physically impossible negative pressure
    _record(
        "out_of_range_pressure",
        "REJECTED",
        atk_pipe.evaluate(
            build_out_of_range_attack(
                cfg.scada_hmac_secret,
                gateway,
                atk_clock.now,
                "atk-range-0001",
                base_ts + timedelta(minutes=20),
                base_pressures,
                target_sensor,
                impossible_pressure_m=-12.5,
            )
        ),
    )

    # Attack 6: Impossible single-step spike (within 0..120m physical bounds, but > MAX_PRESSURE_STEP_M)
    _record(
        "impossible_spike",
        "FLAGGED_SPOOF",
        atk_pipe.evaluate(
            build_impossible_spike_attack(
                cfg.scada_hmac_secret,
                gateway,
                atk_clock.now,
                "atk-spike-0001",
                base_ts + timedelta(minutes=25),
                base_pressures,
                target_sensor,
                spike_delta_m=cfg.max_pressure_step_m + 10.0,
            )
        ),
    )

    # Attack 7: Flat-line freeze spoof on target_sensor over FLATLINE_WINDOW_STEPS
    flat_pipe = TelemetrySecurityPipeline.from_settings(
        settings=cfg,
        expected_sensor_ids=sensor_ids,
        now_fn=atk_clock,
    )
    seq = build_flatline_freeze_sequence(
        secret=cfg.scada_hmac_secret,
        gateway_id=gateway,
        start_sent_utc=atk_clock.now,
        start_reading_ts=base_ts,
        frozen_pressures=base_pressures,
        target_sensor_id=target_sensor,
        num_steps=cfg.flatline_window_steps,
    )
    last_verdict = None
    for idx, env in enumerate(seq):
        atk_clock.now = datetime(2026, 11, 26, 12, 0, 0, tzinfo=timezone.utc) + timedelta(seconds=idx)
        last_verdict = flat_pipe.evaluate(env)
    _record("flatline_freeze", "FLAGGED_SPOOF", last_verdict)

    elapsed_s = time.perf_counter() - t0
    report: dict[str, Any] = {
        "real_2019_stream_audit": {
            "sample_steps": sample_n,
            "num_sensors": len(sensor_ids),
            "status_counts": status_counts,
            "violation_counts": violation_counts,
            "flagged_sensors_top10": dict(
                sorted(flagged_sensors.items(), key=lambda kv: -kv[1])[:10]
            ),
        },
        "tamper_attack_suite": {
            "total_attacks": len(attack_results),
            "attacks_caught": sum(1 for r in attack_results if r["caught"]),
            "all_caught": all(r["caught"] for r in attack_results),
            "results": attack_results,
        },
        "security_config": {
            "hmac_max_skew_seconds": cfg.hmac_max_skew_seconds,
            "nonce_ttl_seconds": cfg.nonce_ttl_seconds,
            "pressure_bounds_m": [cfg.pressure_min_valid_m, cfg.pressure_max_valid_m],
            "max_pressure_step_m": cfg.max_pressure_step_m,
            "flatline_window_steps": cfg.flatline_window_steps,
            "flatline_tolerance_m": cfg.flatline_tolerance_m,
        },
        "elapsed_seconds": round(elapsed_s, 3),
    }

    cfg.processed_dir_path.mkdir(parents=True, exist_ok=True)
    cfg.phase3b_security_report_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report


def main() -> int:
    report = run_phase3b_audit()
    print("=== PHASE 3B: SECURITY LAYER AUDIT & TAMPER DEMO REPORT ===")
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
