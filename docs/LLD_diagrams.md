# AquaGrid — Low-Level Design (LLD) Diagrams

This document provides the **UML Class Diagram** and **Sequence Diagrams** for AquaGrid, matching Review 1 Objective 3 and reflecting the exact implemented codebase (`src/` and `frontend/`).

---

## 1. UML Class Diagram (Core Domain, Security & Microservice Modules)

```mermaid
classDiagram
    class Settings {
        +Path data_raw_dir
        +Path data_processed_dir
        +str epanet_inp_file
        +str repair_depot_node_id
        +float live_detection_alpha
        +str postgres_dsn
        +str rabbitmq_url
        +ensure_not_forbidden_model()
    }

    class SensorResidualCalibrator {
        +int timestep_minutes
        +str profile_period
        +fit(calib_raw_residuals, day_offset)
        +transform(raw_residuals, day_offset) DataFrame
    }

    class GraphHarmonicInterpolator {
        +list~str~ sensor_nodes
        +list~str~ node_ids
        +ndarray node_operator
        +ndarray edge_operator
        +ndarray edge_midpoint_operator
        +ndarray observable_edge_mask
        +reconstruct_nodes(sensor_residuals) ndarray
        +compute_edge_residuals(sensor_residuals) ndarray
    }

    class EdgeResidualDetector {
        +int window_steps
        +int baseline_window_steps
        +bool require_positive_drop
        +float alpha
        +int persistence_steps
        +fit(calib_sensor_residuals)
        +score(sensor_residuals) DataFrame
        +detect_events(sensor_residuals, pipe_distance_fn, cooldown_steps, cooldown_radius_m) DataFrame
    }

    class HotellingT2Detector {
        +list~str~ sensor_nodes
        +float cov_ridge
        +fit(calib_sensor_residuals)
        +score(sensor_residuals) DataFrame
        +detect_events(...) DataFrame
    }

    class StreamingEdgeDetector {
        +deque _buffer
        +ndarray _run_counts
        +from_settings(settings) StreamingEdgeDetector
        +process_frame(reading_timestamp, pressures) dict
        +reset()
        +status_snapshot() dict
    }

    class RepairDispatchRouter {
        +str default_depot_node_id
        +float crew_speed_kmh
        +route_to_link(target_link_id, depot_node_id) DispatchRoute
        +route_to_node(target_node_id, depot_node_id) DispatchRoute
        +route_batch(target_link_ids) list~DispatchRoute~
    }

    class DispatchRoute {
        +str depot_node_id
        +str target_link_id
        +str arrival_node_id
        +tuple node_path
        +tuple edge_path
        +float total_distance_m
        +float estimated_travel_minutes
        +to_dict() dict
    }

    class HmacReplayAuthenticator {
        +frozenset allowed_gateways
        +int max_skew_seconds
        +int nonce_ttl_seconds
        +verify(envelope) list~SecurityViolation~
    }

    class TelemetrySecurityPipeline {
        +frozenset expected_sensors
        +frozenset flatline_exempt_sensors
        +float pressure_min_valid_m
        +float pressure_max_valid_m
        +float max_pressure_step_m
        +from_settings(settings, expected_sensor_ids) TelemetrySecurityPipeline
        +evaluate(envelope) SecurityVerdict
    }

    class PostgresRepository {
        +str dsn
        +initialize()
        +record_verdict(verdict) int
        +list_audit_logs(limit, status) list
        +record_alert(...) dict
        +list_alerts(limit, acknowledged) list
        +acknowledge_alert(alert_id) dict
    }

    class RabbitMQTelemetryPublisher {
        +str amqp_url
        +str queue_name
        +connect()
        +publish_telemetry(message)
    }

    class RabbitMQJsonConsumer {
        +str queue_name
        +start()
        +stop()
    }

    class WebSocketHub {
        +connect(ws)
        +disconnect(ws)
        +broadcast(message)
    }

    EdgeResidualDetector --> GraphHarmonicInterpolator : uses
    StreamingEdgeDetector --> EdgeResidualDetector : wraps
    StreamingEdgeDetector --> SensorResidualCalibrator : uses
    StreamingEdgeDetector --> RepairDispatchRouter : routes alerts via
    RepairDispatchRouter --> DispatchRoute : produces
    TelemetrySecurityPipeline --> HmacReplayAuthenticator : delegates auth
```

---

## 2. Sequence Diagram A — Live Telemetry, Leak Detection, Dijkstra Routing & WebSocket Broadcast

```mermaid
sequenceDiagram
    autonumber
    participant Rep as 2019 SCADA Replayer
    participant Ing as Ingestion Service (:8001)
    participant Sec as TelemetrySecurityPipeline
    participant PG as PostgreSQL (:5432)
    participant MQ as RabbitMQ (:5672)
    participant Det as Detection Service (:8002)
    participant Alt as Alerting & API (:8003)
    participant UI as Next.js Dashboard (:3000)

    Rep->>Ing: POST /api/v1/telemetry (HMAC-signed 33-sensor envelope)
    Ing->>Sec: evaluate(envelope)
    Sec-->>Ing: SecurityVerdict(ACCEPTED)
    Ing->>PG: INSERT INTO security_audit_logs (ACCEPTED)
    Ing->>MQ: Publish JSON frame -> telemetry.valid
    Ing-->>Rep: HTTP 202 Accepted (queued=true)

    MQ->>Det: Consume telemetry.valid
    Det->>Det: StreamingEdgeDetector.process_frame() (Laplacian + adaptive z-score)
    Det->>MQ: Publish 785-node frame -> telemetry.processed
    alt Leak Alarm Triggered (z > alpha for persistence_steps)
        Det->>Det: RepairDispatchRouter.route_to_link(flagged_link_id)
        Det->>MQ: Publish leak alert + Dijkstra route -> alerts.leak
    end

    MQ->>Alt: Consume telemetry.processed
    Alt->>UI: WebSocket /ws/live {type: "telemetry_frame"}

    MQ->>Alt: Consume alerts.leak
    Alt->>PG: INSERT INTO leak_alerts (with route_json)
    Alt->>UI: WebSocket /ws/live {type: "leak_alert"}
    UI->>UI: Highlight pipe + animate Dijkstra route on HTML5 Canvas
```

---

## 3. Sequence Diagram B — Tampered / Spoofed Telemetry Rejection (STRIDE Defense)

```mermaid
sequenceDiagram
    autonumber
    participant Att as Rogue Gateway / Tamper Simulator
    participant Ing as Ingestion Service (:8001)
    participant Auth as HmacReplayAuthenticator
    participant Val as TelemetrySecurityPipeline
    participant PG as PostgreSQL (:5432)
    participant MQ as RabbitMQ (:5672)
    participant UI as Security Audit Panel (:3000)

    Att->>Ing: POST /api/v1/telemetry (invalid HMAC / replay / out-of-range / spike / flatline)
    Ing->>Val: evaluate(envelope)
    Val->>Auth: verify(gateway allowlist, skew, HMAC, nonce)
    alt Auth or Replay Failure
        Auth-->>Val: [INVALID_HMAC | REPLAY_NONCE | UNAUTHORIZED_GATEWAY | TIMESTAMP_SKEW]
        Val-->>Ing: SecurityVerdict(REJECTED) -- nonce NOT recorded on bad HMAC
    else Physical Bound or Spoof Failure
        Val-->>Ing: SecurityVerdict(REJECTED | FLAGGED_SPOOF) -- trusted history NOT overwritten
    end

    Ing->>PG: INSERT INTO security_audit_logs (status, violation_codes, details)
    Note over Ing,MQ: ZERO messages published to RabbitMQ telemetry.valid
    Ing-->>Att: HTTP 403 / 422 (queued=false)

    UI->>PG: GET :8003/api/v1/audit/logs & /summary
    PG-->>UI: Updated REJECTED / FLAGGED_SPOOF counters & audit rows
```

---

## 4. Sequence Diagram C — Zero-Leakage Offline Batch Evaluation (BattLeDIM 2020)

```mermaid
sequenceDiagram
    autonumber
    participant CLI as run_phase2b.py
    participant WNTR as Nominal Baseline (L-TOWN.inp)
    participant Cal as SensorResidualCalibrator
    participant Det as Adaptive Edge-Residual & Hotelling T²
    participant Scorer as BattLeDIM 300m Scorer
    participant Out as evaluation_2019_report.json

    CLI->>WNTR: Load converged 7-day baseline + verified day_offsets (2018=0, 2019=6)
    CLI->>Cal: Fit daily median bias strictly on 2018 SCADA
    CLI->>Det: Fit per-edge Median/MAD & T² covariance strictly on 2018
    loop Alpha Grid on 2018 Historical Leaks (14 leaks)
        CLI->>Det: detect_events(calib_2018, alpha)
        CLI->>Scorer: Score within 300m pipe distance & active lifetime
    end
    CLI->>CLI: Freeze best 2018 alpha (Edge=8.0, T²=3.5)
    CLI->>Det: Blind inference on 2019 SCADA (zero 2019 label feedback)
    CLI->>Scorer: Score frozen 2019 events against 23 active 2019 ground-truth leaks
    Scorer-->>Out: Write Precision, Recall, FP, Matched/Missed leaks & Static Ablation
```
