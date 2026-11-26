"""Verification tests for Phase 5b: LLD UML diagrams, README accuracy & Next.js build config."""

from __future__ import annotations

import json

from src.config import PROJECT_ROOT, get_settings


def test_lld_diagrams_document_contains_class_and_three_sequence_diagrams() -> None:
    lld_path = PROJECT_ROOT / "docs" / "LLD_diagrams.md"
    assert lld_path.is_file(), f"Missing LLD document at {lld_path}"
    text = lld_path.read_text(encoding="utf-8")

    assert "classDiagram" in text
    assert text.count("sequenceDiagram") >= 3
    for symbol in [
        "GraphHarmonicInterpolator",
        "EdgeResidualDetector",
        "HotellingT2Detector",
        "StreamingEdgeDetector",
        "RepairDispatchRouter",
        "TelemetrySecurityPipeline",
        "HmacReplayAuthenticator",
        "PostgresRepository",
        "WebSocketHub",
        "telemetry.valid",
        "alerts.leak",
    ]:
        assert symbol in text, f"LLD document missing core class/queue: {symbol}"


def test_readme_reports_verified_metrics_and_excludes_banned_claims() -> None:
    settings = get_settings()
    readme_path = PROJECT_ROOT / "README.md"
    assert readme_path.is_file(), f"Missing README at {readme_path}"
    text = readme_path.read_text(encoding="utf-8")

    report = json.loads(settings.eval_report_2019_path.read_text(encoding="utf-8"))
    edge_tp = report["benchmark_2019_comparison"]["adaptive_edge_residual"]["tp"]
    t2_tp = report["benchmark_2019_comparison"]["adaptive_hotelling_t2"]["tp"]
    assert f"**{edge_tp}**" in text
    assert f"| {t2_tp} |" in text
    assert "docs/STRIDE_threat_model.md" in text
    assert "docs/LLD_diagrams.md" in text

    for banned in ["Zhang & Finka", "Procedia Engineering", "18 teams"]:
        assert banned not in text, f"README contains banned/unverified claim: {banned}"


def test_frontend_next_config_pins_output_file_tracing_root_and_has_no_hardcoded_urls() -> None:
    next_cfg = (PROJECT_ROOT / "frontend" / "next.config.ts").read_text(encoding="utf-8")
    assert "outputFileTracingRoot" in next_cfg

    for subdir in ["components", "lib"]:
        base = PROJECT_ROOT / "frontend" / subdir
        for ts_file in base.glob("*.ts*"):
            if ts_file.name == "config.ts":
                continue
            content = ts_file.read_text(encoding="utf-8")
            assert "http://localhost:800" not in content, f"Hardcoded backend URL in {ts_file}"
            assert "ws://localhost:800" not in content, f"Hardcoded WS URL in {ts_file}"
