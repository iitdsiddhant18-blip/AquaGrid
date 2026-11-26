"""Verification tests for Phase 4b: streaming detector parity, Detection & Alerting APIs, WS & Docker."""

from __future__ import annotations

import warnings
warnings.filterwarnings("ignore", message=".*starlette.testclient.*")

import asyncio
from datetime import datetime, timezone

import networkx as nx
import numpy as np
import pandas as pd
import pytest
import yaml
from fastapi.testclient import TestClient

from src.config import PROJECT_ROOT, get_settings
from src.data.graph_loader import load_network_graph
from src.detection.calibration import SensorResidualCalibrator
from src.detection.edge_residual import EdgeResidualDetector
from src.detection.laplacian import GraphHarmonicInterpolator
from src.detection.streaming import StreamingEdgeDetector
from src.evaluation.battledim_scorer import PipeDistanceLookup
from src.messaging.rabbitmq import InMemoryJsonPublisher
from src.routing.dijkstra import RepairDispatchRouter
from src.services.alerting_app import create_alerting_app
from src.services.detection_app import create_detection_app
from src.storage.postgres import InMemoryAuditRepository


def _make_mini_streaming_detector() -> tuple[StreamingEdgeDetector, list[str]]:
    """Build a deterministic 5-node streaming detector without warm-start for pure unit tests."""
    g = nx.Graph()
    for i in range(5):
        g.add_node(f"n{i}", node_type="junction", x=float(i * 100), y=0.0, elevation_m=0.0)
    g.add_edge("n0", "n1", link_id="p1", link_type="pipe", length_m=100.0)
    g.add_edge("n1", "n2", link_id="p2", link_type="pipe", length_m=100.0)
    g.add_edge("n2", "n3", link_id="p3", link_type="pipe", length_m=200.0)
    g.add_edge("n3", "n4", link_id="p4", link_type="pipe", length_m=200.0)

    sensors = ["n0", "n2", "n4"]
    nodes = sorted(g.nodes)
    weekly = pd.DataFrame(
        {nid: np.full(2016, 50.0, dtype=np.float32) for nid in nodes},
        index=pd.RangeIndex(2016),
    )

    rng = np.random.default_rng(101)
    ts_cal = pd.date_range("2018-01-01", periods=300, freq="5min")
    cal_df = pd.DataFrame(rng.normal(0.0, 0.03, size=(300, 3)), index=ts_cal, columns=sensors)

    calibrator = SensorResidualCalibrator(timestep_minutes=5, profile_period="daily").fit(
        pd.DataFrame(np.zeros((288, 3), dtype=np.float32), index=ts_cal[:288], columns=sensors)
    )
    interp = GraphHarmonicInterpolator(g, sensors, operator_norm_eps=1e-8)
    edge_det = EdgeResidualDetector(
        interpolator=interp,
        window_steps=6,
        baseline_window_steps=20,
        require_positive_drop=True,
        alpha=5.0,
        persistence_steps=3,
        min_edge_mad_m=1e-5,
    ).fit(cal_df)

    lookup = PipeDistanceLookup(g)
    router = RepairDispatchRouter(g, default_depot_node_id="n0", crew_speed_kmh=30.0)
    stream_det = StreamingEdgeDetector(
        edge_detector=edge_det,
        calibrator=calibrator,
        weekly_baseline=weekly,
        day_offset_by_year={2018: 0, 2019: 0},
        timestep_minutes=5,
        pipe_distance_fn=lookup.distance_m,
        router=router,
        cooldown_steps=30,
        cooldown_radius_m=300.0,
        alpha=5.0,
        historical_calibrated_df=None,
        warm_start_enabled=False,
    )
    return stream_det, sensors


def test_streaming_detector_catches_synthetic_leak_and_attaches_dijkstra_route() -> None:
    det, sensors = _make_mini_streaming_detector()
    rng = np.random.default_rng(202)
    ts = pd.date_range("2019-01-01", periods=80, freq="5min", tz="UTC")
    obs = 50.0 - rng.normal(0.0, 0.03, size=(80, 3))
    # Sustained pressure drop near n4 starting at step 40 -> positive residual on n4
    obs[40:, 2] -= 1.5

    emitted = []
    last_frame = None
    for i, stamp in enumerate(ts):
        out = det.process_frame(stamp, {s: float(obs[i, j]) for j, s in enumerate(sensors)})
        last_frame = out["frame"]
        emitted.extend(out["alerts"])

    assert last_frame is not None
    assert last_frame["is_warm"] is True
    assert len(last_frame["node_residuals"]) == 5
    assert len(last_frame["node_pressures"]) == 5
    assert len(emitted) == 1
    assert emitted[0]["flagged_link_id"] in {"p3", "p4"}
    assert emitted[0]["route"]["depot_node_id"] == "n0"
    assert emitted[0]["route"]["total_distance_m"] > 0.0


def test_streaming_detector_suppresses_repair_recovery_and_enforces_cooldown() -> None:
    """Deliberately feed a repair recovery (pressure rises) -> 0 alerts."""
    det, sensors = _make_mini_streaming_detector()
    rng = np.random.default_rng(303)
    ts = pd.date_range("2019-01-01", periods=80, freq="5min", tz="UTC")
    obs = 50.0 - rng.normal(0.0, 0.03, size=(80, 3))
    obs[:45, 2] -= 1.5  # pre-existing leak repaired at step 45 -> negative delta_r

    emitted = []
    for i, stamp in enumerate(ts):
        out = det.process_frame(stamp, {s: float(obs[i, j]) for j, s in enumerate(sensors)})
        emitted.extend(out["alerts"])
    assert emitted == []


def test_streaming_detector_rejects_missing_sensor_or_invalid_timestamp() -> None:
    det, _ = _make_mini_streaming_detector()
    with pytest.raises(ValueError, match="missing required sensors"):
        det.process_frame("2019-01-01T00:00:00Z", {"n0": 50.0})
    with pytest.raises(ValueError):
        det.process_frame("not-a-timestamp", {"n0": 50.0, "n2": 50.0, "n4": 50.0})


def test_real_ltown_streaming_detector_catches_2019_p523_burst_with_exact_batch_parity() -> None:
    """Feed 80 real Jan 15-16 2019 frames (p523 burst) and confirm streaming matches Part 2b batch."""
    settings = get_settings()
    det = StreamingEdgeDetector.from_settings(settings)
    p2019 = pd.read_parquet(settings.processed_dir_path / "scada_2019_pressures.parquet")
    slice_df = p2019.iloc[
        settings.burst_demo_start_step : settings.burst_demo_start_step + settings.burst_demo_steps
    ]
    sensor_cols = list(slice_df.columns)

    alerts = []
    for ts, row in slice_df.iterrows():
        out = det.process_frame(
            pd.Timestamp(ts).tz_localize("UTC"),
            {s: float(row[s]) for s in sensor_cols},
        )
        alerts.extend(out["alerts"])

    assert len(alerts) >= 1
    first = alerts[0]
    assert first["flagged_link_id"] == "p497"
    assert first["reading_timestamp"].startswith("2019-01-16T01:20:00")
    assert first["route"]["depot_node_id"] == settings.repair_depot_node_id
    assert first["route"]["arrival_node_id"] == "n123"
    assert first["route"]["total_distance_m"] == pytest.approx(2034.713, abs=0.05)


def test_detection_service_health_status_handler_and_reset() -> None:
    settings = get_settings()
    mini_det, sensors = _make_mini_streaming_detector()
    pub = InMemoryJsonPublisher()
    app = create_detection_app(
        settings=settings,
        detector=mini_det,
        publisher=pub,
        enable_broker_consumer=False,
    )
    with TestClient(app) as client:
        assert client.get("/health").json()["status"] == "ok"
        asyncio.run(
            app.state.handle_telemetry_message(
                {
                    "reading_timestamp": "2019-01-01T00:00:00+00:00",
                    "pressures": {s: 50.0 for s in sensors},
                }
            )
        )
        assert client.get("/api/v1/detector/status").json()["frames_processed"] == 1
        assert len(pub.messages_by_queue[settings.rabbitmq_live_frames_queue]) == 1
        assert client.post("/api/v1/detector/reset").json()["detector"]["frames_processed"] == 0


def test_alerting_service_topology_and_evaluation_report_endpoints() -> None:
    settings = get_settings()
    repo = InMemoryAuditRepository()
    app = create_alerting_app(settings=settings, repository=repo, enable_broker_consumers=False)
    with TestClient(app) as client:
        assert client.get("/health").json()["status"] == "ok"

        topo = client.get("/api/v1/network/topology").json()
        assert topo["num_nodes"] == 785
        assert topo["num_edges"] == 909
        assert topo["num_sensors"] == 33
        assert topo["depot_node_id"] == settings.repair_depot_node_id

        rep = client.get("/api/v1/evaluation/report").json()
        assert rep["benchmark_2019_comparison"]["adaptive_edge_residual"]["tp"] == 20


def test_alerting_service_on_demand_dijkstra_route_and_404_on_unknown_link() -> None:
    settings = get_settings()
    repo = InMemoryAuditRepository()
    app = create_alerting_app(settings=settings, repository=repo, enable_broker_consumers=False)
    with TestClient(app) as client:
        ok = client.get("/api/v1/route/p497")
        assert ok.status_code == 200
        assert ok.json()["route"]["total_distance_m"] == pytest.approx(2034.713, abs=0.05)

        missing = client.get("/api/v1/route/p_does_not_exist")
        assert missing.status_code == 404


def test_alerting_service_records_lists_and_acknowledges_alerts() -> None:
    settings = get_settings()
    repo = InMemoryAuditRepository()
    app = create_alerting_app(settings=settings, repository=repo, enable_broker_consumers=False)
    with TestClient(app) as client:
        saved = asyncio.run(
            app.state.handle_alert_message(
                {
                    "detected_at_utc": datetime(2026, 11, 26, 10, 0, 0, tzinfo=timezone.utc).isoformat(),
                    "reading_timestamp": "2019-01-16T01:20:00+00:00",
                    "detector_name": "adaptive_edge_residual",
                    "flagged_link_id": "p497",
                    "score": 12.55,
                    "route": {"total_distance_m": 2034.713},
                }
            )
        )
        assert saved["id"] == 1
        assert saved["acknowledged"] is False

        listed = client.get("/api/v1/alerts?acknowledged=false").json()
        assert listed["count"] == 1

        ack = client.patch("/api/v1/alerts/1/acknowledge")
        assert ack.status_code == 200
        assert ack.json()["alert"]["acknowledged"] is True

        assert client.patch("/api/v1/alerts/9999/acknowledge").status_code == 404


def test_alerting_service_websocket_broadcasts_live_frame_and_leak_alert() -> None:
    settings = get_settings()
    repo = InMemoryAuditRepository()
    app = create_alerting_app(settings=settings, repository=repo, enable_broker_consumers=False)
    with TestClient(app) as client:
        with client.websocket_connect("/ws/live") as ws:
            hello = ws.receive_json()
            assert hello["type"] == "connected"

            asyncio.run(
                app.state.handle_live_frame_message(
                    {"reading_timestamp": "2019-01-16T01:20:00+00:00", "max_score": 12.55}
                )
            )
            frame_msg = ws.receive_json()
            assert frame_msg["type"] == "telemetry_frame"
            assert frame_msg["data"]["max_score"] == 12.55

            asyncio.run(
                app.state.handle_alert_message(
                    {
                        "detected_at_utc": datetime(2026, 11, 26, 10, 5, 0, tzinfo=timezone.utc).isoformat(),
                        "reading_timestamp": "2019-01-16T01:20:00+00:00",
                        "detector_name": "adaptive_edge_residual",
                        "flagged_link_id": "p497",
                        "score": 12.55,
                        "route": {"total_distance_m": 2034.713},
                    }
                )
            )
            alert_msg = ws.receive_json()
            assert alert_msg["type"] == "leak_alert"
            assert alert_msg["data"]["flagged_link_id"] == "p497"


def test_dockerfile_and_docker_compose_define_all_5_services_cleanly() -> None:
    compose_path = PROJECT_ROOT / "docker-compose.yml"
    dockerfile_path = PROJECT_ROOT / "Dockerfile"
    dockerignore_path = PROJECT_ROOT / ".dockerignore"
    assert compose_path.is_file()
    assert dockerfile_path.is_file()
    assert dockerignore_path.is_file()

    compose_cfg = yaml.safe_load(compose_path.read_text(encoding="utf-8"))
    services = set(compose_cfg["services"].keys())
    assert services == {"postgres", "rabbitmq", "ingestion", "detection", "alerting"}
    for svc_name in ["ingestion", "detection", "alerting"]:
        svc = compose_cfg["services"][svc_name]
        assert "healthcheck" in svc
        assert "./data:/app/data:ro" in svc["volumes"]
    assert "L-TOWN_Real" not in compose_path.read_text(encoding="utf-8")
