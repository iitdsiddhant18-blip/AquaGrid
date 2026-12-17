"""Alerting & Dashboard API Service (:8003): consumes alerts/frames, stores to Postgres, streams WebSockets."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import datetime
from typing import Any

import pandas as pd
from fastapi import FastAPI, HTTPException, Query, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from src.config import Settings, get_settings
from src.data.graph_loader import load_network_graph
from src.messaging.rabbitmq import RabbitMQJsonConsumer
from src.routing.dijkstra import RepairDispatchRouter
from src.routing.isolation import ValveIsolationSolver
from src.services.replayer import ScadaReplayer
from src.storage.postgres import (
    AuditRepository,
    InMemoryAuditRepository,
    PostgresRepository,
)


class WebSocketHub:
    """Manages active dashboard WebSocket connections and broadcasts JSON messages safely."""

    def __init__(self) -> None:
        self._clients: set[WebSocket] = set()

    @property
    def client_count(self) -> int:
        return len(self._clients)

    async def connect(self, ws: WebSocket) -> None:
        await ws.accept()
        self._clients.add(ws)

    def disconnect(self, ws: WebSocket) -> None:
        self._clients.discard(ws)

    async def broadcast(self, message: dict[str, Any]) -> None:
        dead: list[WebSocket] = []
        for client in list(self._clients):
            try:
                await client.send_json(message)
            except Exception:
                dead.append(client)
        for client in dead:
            self._clients.discard(client)


class BurstReplayRequest(BaseModel):
    start_step: int | None = Field(default=None, ge=0)
    limit: int | None = Field(default=None, ge=1, le=2000)
    tick_delay_sec: float | None = Field(default=None, ge=0.0, le=5.0)


def build_topology_payload(settings: Settings) -> tuple[dict[str, Any], RepairDispatchRouter]:
    """Load real L-TOWN.inp graph & sensor metadata for the Canvas map and on-demand Dijkstra routing."""
    graph, meta = load_network_graph(
        settings.epanet_inp_path,
        min_non_pipe_length_m=settings.min_non_pipe_link_length_m,
        forbidden_patterns=settings.forbidden_patterns_list,
    )
    pq_path = settings.processed_dir_path / "scada_2019_pressures.parquet"
    sensor_set = set(pd.read_parquet(pq_path).iloc[:1].columns)

    node_ids = sorted(graph.nodes)
    nodes_list: list[dict[str, Any]] = []
    xs: list[float] = []
    ys: list[float] = []
    for nid in node_ids:
        attrs = graph.nodes[nid]
        x = float(attrs["x"])
        y = float(attrs["y"])
        xs.append(x)
        ys.append(y)
        nodes_list.append(
            {
                "id": nid,
                "x": round(x, 3),
                "y": round(y, 3),
                "node_type": str(attrs["node_type"]),
                "elevation_m": round(float(attrs["elevation_m"]), 3),
                "is_sensor": nid in sensor_set,
                "is_depot": nid == settings.repair_depot_node_id,
            }
        )

    edges_raw: list[dict[str, Any]] = []
    for u, v, attrs in graph.edges(data=True):
        edges_raw.append(
            {
                "link_id": str(attrs["link_id"]),
                "u": str(u),
                "v": str(v),
                "length_m": round(float(attrs["length_m"]), 3),
                "link_type": str(attrs["link_type"]),
            }
        )
    edges_list = sorted(edges_raw, key=lambda e: e["link_id"])

    topology = {
        "inp_file": meta["inp_file"],
        "depot_node_id": settings.repair_depot_node_id,
        "num_nodes": len(nodes_list),
        "num_edges": len(edges_list),
        "num_sensors": len(sensor_set),
        "total_pipe_length_km": meta["total_pipe_length_km"],
        "bounds": {
            "min_x": round(min(xs), 3),
            "max_x": round(max(xs), 3),
            "min_y": round(min(ys), 3),
            "max_y": round(max(ys), 3),
        },
        "nodes": nodes_list,
        "edges": edges_list,
    }
    router = RepairDispatchRouter(
        graph=graph,
        default_depot_node_id=settings.repair_depot_node_id,
        crew_speed_kmh=settings.repair_crew_speed_kmh,
    )
    return topology, router


def create_alerting_app(
    settings: Settings | None = None,
    repository: AuditRepository | None = None,
    enable_broker_consumers: bool = True,
    enable_rabbitmq: bool = True,
) -> FastAPI:
    """Factory creating the Alerting & Dashboard API FastAPI app with optional test injection."""
    if not enable_rabbitmq:
        enable_broker_consumers = False

    cfg = settings or get_settings()
    if repository is not None:
        repo: AuditRepository = repository
    elif not enable_rabbitmq:
        repo = InMemoryAuditRepository()
    else:
        repo = PostgresRepository(cfg.postgres_dsn)

    topology, router = build_topology_payload(cfg)
    isolation_solver = ValveIsolationSolver(router.graph)
    hub = WebSocketHub()

    state: dict[str, Any] = {
        "latest_frame": None,
        "frames_received": 0,
        "alerts_received": 0,
        "replay_task": None,
        "replay_status": {"running": False, "last_summary": None, "last_error": None},
    }

    async def handle_alert_message(message: dict[str, Any]) -> dict[str, Any]:
        saved = repo.record_alert(
            detected_at_utc=datetime.fromisoformat(message["detected_at_utc"]),
            reading_timestamp=datetime.fromisoformat(message["reading_timestamp"]),
            detector_name=str(message["detector_name"]),
            flagged_link_id=str(message["flagged_link_id"]),
            score=float(message["score"]),
            route=dict(message.get("route", {})),
        )
        state["alerts_received"] += 1
        await hub.broadcast({"type": "leak_alert", "data": saved})
        return saved

    async def handle_live_frame_message(message: dict[str, Any]) -> None:
        state["latest_frame"] = message
        state["frames_received"] += 1
        await hub.broadcast({"type": "telemetry_frame", "data": message})

    alert_consumer: RabbitMQJsonConsumer | None = (
        RabbitMQJsonConsumer(
            amqp_url=cfg.rabbitmq_url,
            queue_name=cfg.rabbitmq_alerts_queue,
            handler=handle_alert_message,
        )
        if enable_broker_consumers
        else None
    )
    frame_consumer: RabbitMQJsonConsumer | None = (
        RabbitMQJsonConsumer(
            amqp_url=cfg.rabbitmq_url,
            queue_name=cfg.rabbitmq_live_frames_queue,
            handler=handle_live_frame_message,
        )
        if enable_broker_consumers
        else None
    )

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        repo.initialize()
        if alert_consumer is not None:
            await alert_consumer.start()
        if frame_consumer is not None:
            await frame_consumer.start()
        try:
            yield
        finally:
            task = state["replay_task"]
            if task is not None and not task.done():
                task.cancel()
            if frame_consumer is not None:
                await frame_consumer.stop()
            if alert_consumer is not None:
                await alert_consumer.stop()

    app = FastAPI(
        title="AquaGrid Alerting & Dashboard API",
        version="0.4.1",
        lifespan=lifespan,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=cfg.cors_origins_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.state.handle_alert_message = handle_alert_message
    app.state.handle_live_frame_message = handle_live_frame_message
    app.state.hub = hub
    app.state.router = router
    app.state.isolation_solver = isolation_solver
    app.state.store = repo

    def record_alert_for_test(link_id: str, score: float = 12.55) -> dict[str, Any]:
        from datetime import timezone
        now = datetime.now(timezone.utc)
        return repo.record_alert(
            detected_at_utc=now,
            reading_timestamp=now,
            detector_name="test_detector",
            flagged_link_id=link_id,
            score=score,
            route={},
        )
    app.state.record_alert_for_test = record_alert_for_test

    def _find_alert(alert_id: int) -> dict[str, Any] | None:
        if hasattr(repo, "_alerts"):
            for a in getattr(repo, "_alerts"):
                if a["id"] == int(alert_id):
                    return dict(a)
            return None
        if hasattr(repo, "_connect"):
            try:
                with getattr(repo, "_connect")() as conn:
                    with conn.cursor() as cur:
                        cur.execute(
                            """
                            SELECT id, detected_at_utc, reading_timestamp, detector_name,
                                   flagged_link_id, score, route_json, acknowledged
                            FROM leak_alerts
                            WHERE id = %s
                            """,
                            (int(alert_id),),
                        )
                        row = cur.fetchone()
                        if row:
                            return {
                                "id": row[0],
                                "detected_at_utc": row[1].isoformat() if hasattr(row[1], "isoformat") else str(row[1]),
                                "reading_timestamp": row[2].isoformat() if hasattr(row[2], "isoformat") else str(row[2]),
                                "detector_name": row[3],
                                "flagged_link_id": row[4],
                                "score": float(row[5]),
                                "route": row[6] if isinstance(row[6], dict) else json.loads(row[6]),
                                "acknowledged": bool(row[7]),
                            }
            except Exception:
                pass
        for a in repo.list_alerts(limit=500):
            if a["id"] == int(alert_id):
                return a
        return None

    @app.get("/health")
    async def health() -> dict[str, Any]:
        return {
            "service": "aquagrid-alerting",
            "status": "ok",
            "postgres_ok": repo.ping(),
            "ws_clients": hub.client_count,
            "frames_received": state["frames_received"],
            "alerts_received": state["alerts_received"],
        }

    @app.get("/api/v1/network/topology")
    async def get_network_topology() -> dict[str, Any]:
        return topology

    @app.get("/api/v1/live/latest")
    async def get_latest_live_frame() -> dict[str, Any]:
        return {
            "frames_received": state["frames_received"],
            "latest_frame": state["latest_frame"],
        }

    @app.get("/api/v1/alerts")
    async def get_alerts(
        limit: int = Query(default=50, ge=1, le=500),
        acknowledged: bool | None = Query(default=None),
    ) -> dict[str, Any]:
        alerts = repo.list_alerts(limit=limit, acknowledged=acknowledged)
        return {
            "count": len(alerts),
            "summary": repo.alert_summary(),
            "alerts": alerts,
        }

    @app.patch("/api/v1/alerts/{alert_id}/acknowledge")
    async def acknowledge_alert(alert_id: int) -> dict[str, Any]:
        updated = repo.acknowledge_alert(alert_id)
        if updated is None:
            raise HTTPException(status_code=404, detail=f"Leak alert {alert_id} not found.")
        await hub.broadcast({"type": "alert_acknowledged", "data": updated})
        return {"alert": updated}

    @app.get("/api/v1/route/{link_id}")
    async def get_dispatch_route(
        link_id: str,
        depot: str | None = Query(default=None),
        speed_kmh: float | None = Query(default=None, gt=0.0),
    ) -> dict[str, Any]:
        try:
            route = router.route_to_link(link_id, depot_node_id=depot, crew_speed_kmh=speed_kmh)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {"route": route.to_dict()}

    @app.get("/api/v1/network/isolation/{link_id}")
    async def get_network_isolation(
        link_id: str,
        pressure_m: float | None = Query(default=None),
        leak_diameter_mm: float = Query(default=20.0),
        elapsed_hours: float = Query(default=1.0),
        tariff_inr_per_m3: float = Query(default=25.0),
    ) -> dict[str, Any]:
        if pressure_m is not None:
            pressure_head = pressure_m
            pressure_source = "user_param"
        else:
            pressure_source = "nominal_default"
            pressure_head = 40.0
            latest = state.get("latest_frame")
            if latest and isinstance(latest, dict) and "node_pressures" in latest:
                np_data = latest["node_pressures"]
                edge_nodes = isolation_solver.edge_to_nodes.get(link_id)
                if edge_nodes is not None:
                    u, v = edge_nodes
                    if isinstance(np_data, dict) and u in np_data and v in np_data:
                        pressure_head = (float(np_data[u]) + float(np_data[v])) / 2.0
                        pressure_source = "live_frame"
                    elif isinstance(np_data, (list, tuple)) and hasattr(router, "node_ids"):
                        try:
                            u_idx = router.node_ids.index(u)
                            v_idx = router.node_ids.index(v)
                            pressure_head = (float(np_data[u_idx]) + float(np_data[v_idx])) / 2.0
                            pressure_source = "live_frame"
                        except (ValueError, IndexError):
                            pass

        try:
            impact = isolation_solver.analyze_leak_impact(
                link_id,
                pressure_head_m=pressure_head,
                leak_diameter_mm=leak_diameter_mm,
                elapsed_hours=elapsed_hours,
                tariff_inr_per_m3=tariff_inr_per_m3,
            )
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

        return {"link_id": link_id, "pressure_source": pressure_source, **impact}

    @app.get("/api/v1/alerts/{alert_id}/isolation")
    async def get_alert_isolation(
        alert_id: int,
        leak_diameter_mm: float = Query(default=20.0),
        elapsed_hours: float = Query(default=1.0),
        tariff_inr_per_m3: float = Query(default=25.0),
    ) -> dict[str, Any]:
        alert = _find_alert(alert_id)
        if alert is None:
            raise HTTPException(status_code=404, detail=f"Leak alert {alert_id} not found.")

        flagged_link = alert["flagged_link_id"]
        pressure_head = 40.0
        latest = state.get("latest_frame")
        if latest and isinstance(latest, dict) and "node_pressures" in latest:
            np_data = latest["node_pressures"]
            edge_nodes = isolation_solver.edge_to_nodes.get(flagged_link)
            if edge_nodes is not None:
                u, v = edge_nodes
                if isinstance(np_data, dict) and u in np_data and v in np_data:
                    pressure_head = (float(np_data[u]) + float(np_data[v])) / 2.0

        try:
            impact = isolation_solver.analyze_leak_impact(
                flagged_link,
                pressure_head_m=pressure_head,
                leak_diameter_mm=leak_diameter_mm,
                elapsed_hours=elapsed_hours,
                tariff_inr_per_m3=tariff_inr_per_m3,
            )
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

        return {
            "alert_id": alert_id,
            "flagged_link_id": flagged_link,
            "score": alert["score"],
            **impact,
        }

    @app.get("/api/v1/evaluation/report")
    async def get_evaluation_report() -> dict[str, Any]:
        if not cfg.eval_report_2019_path.is_file():
            raise HTTPException(
                status_code=404,
                detail=f"Evaluation report not found: {cfg.eval_report_2019_path.name}",
            )
        return json.loads(cfg.eval_report_2019_path.read_text(encoding="utf-8"))

    @app.get("/api/v1/audit/logs")
    async def get_audit_logs(
        limit: int = Query(default=50, ge=1, le=500),
        status: str | None = Query(default=None),
        nonce_prefix: str | None = Query(default=None),
    ) -> dict[str, Any]:
        logs = repo.list_audit_logs(limit=limit, status=status, nonce_prefix=nonce_prefix)
        return {"count": len(logs), "logs": logs}

    @app.get("/api/v1/audit/summary")
    async def get_audit_summary(
        nonce_prefix: str | None = Query(default=None),
    ) -> dict[str, Any]:
        return repo.audit_summary(nonce_prefix=nonce_prefix)

    @app.get("/api/v1/replay/status")
    async def get_replay_status() -> dict[str, Any]:
        return dict(state["replay_status"])

    @app.post("/api/v1/replay/start")
    async def start_burst_replay(req: BurstReplayRequest | None = None) -> dict[str, Any]:
        """Trigger a real HMAC-signed 2019 SCADA replay against the Ingestion microservice."""
        task = state["replay_task"]
        if task is not None and not task.done():
            return {"started": False, "reason": "Replay already in progress.", "status": state["replay_status"]}

        body = req or BurstReplayRequest()
        start_step = cfg.burst_demo_start_step if body.start_step is None else body.start_step
        limit = cfg.burst_demo_steps if body.limit is None else body.limit
        delay = cfg.burst_demo_tick_delay_sec if body.tick_delay_sec is None else body.tick_delay_sec

        async def _run() -> None:
            state["replay_status"] = {
                "running": True,
                "start_step": start_step,
                "limit": limit,
                "last_summary": None,
                "last_error": None,
            }
            try:
                replayer = ScadaReplayer(settings=cfg)
                summary = await replayer.replay(
                    start_step=start_step,
                    limit=limit,
                    tick_delay_sec=delay,
                    nonce_prefix="ui-burst-replay",
                )
                state["replay_status"] = {
                    "running": False,
                    "start_step": start_step,
                    "limit": limit,
                    "last_summary": summary,
                    "last_error": None,
                }
            except Exception as exc:
                state["replay_status"] = {
                    "running": False,
                    "start_step": start_step,
                    "limit": limit,
                    "last_summary": None,
                    "last_error": f"{type(exc).__name__}: {exc}",
                }

        state["replay_task"] = asyncio.create_task(_run())
        return {
            "started": True,
            "start_step": start_step,
            "limit": limit,
            "tick_delay_sec": delay,
        }

    @app.websocket("/ws/live")
    async def websocket_live(ws: WebSocket) -> None:
        await hub.connect(ws)
        try:
            await ws.send_json(
                {
                    "type": "connected",
                    "data": {
                        "frames_received": state["frames_received"],
                        "alerts_received": state["alerts_received"],
                        "latest_frame": state["latest_frame"],
                    },
                }
            )
            while True:
                await ws.receive_text()
        except WebSocketDisconnect:
            hub.disconnect(ws)
        except Exception:
            hub.disconnect(ws)

    return app


def get_app() -> FastAPI:
    """Lazy ASGI app factory for uvicorn (`uvicorn src.services.alerting_app:get_app --factory`)."""
    return create_alerting_app()
