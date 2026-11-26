# AquaGrid: A Distributed, Graph-Based Water Infrastructure Monitoring and Leak Detection Platform

> Societal Project (`1BSOP308`) | BMSIT&M, Dept. of CSE | 2026–27 | Batch No: 51 | Section: E
> **Team:** Divyansh Singh (`1BY25CS097`) · Siddhant Jain (`1TD25CS287`) · Manaswi Raj (`1BY25CS169`) · Abhigyan (`1BY25CS013`)
> **Guide:** Prof. Sarfaraz Ahmed Somsagar (Assistant Professor)
> **SDGs:** SDG 6.4 (Water-use efficiency), SDG 9.1 (Resilient infrastructure), SDG 12.2 (Efficient resource use)

---

## 1. Purpose & Scope

Urban water utilities lose a large share of treated drinking water to hidden underground pipe leaks. Because instrumenting every junction is economically infeasible, utilities only observe pressure at a sparse subset of junctions while consumer demand fluctuates continuously.

**AquaGrid** is a software-based, graph-driven monitoring and leak-detection platform validated on the public **BattLeDIM 2020 (L-Town)** benchmark dataset. It:

1. **Models** the water distribution network as a weighted graph (junctions as nodes, pipes as edges weighted by length).
2. **Detects & localises** leaking pipes from sparse pressure sensors using expected-vs-observed residual analysis and robust statistical thresholding, benchmarked honestly against known labelled leak events.
3. **Routes** repair crews to flagged pipes using Dijkstra's shortest-path algorithm.
4. **Operates** as a containerised microservice pipeline (ingestion, message queue, detection, alerting, and web dashboard) protected by an ingestion security layer.

### Explicitly Out of Scope
- Live city-wide deployment or installation of physical IoT/SCADA hardware sensors.
- Kubernetes orchestration, mobile applications, or user/role-management UI.
- Claiming or fabricating accuracy numbers prior to running the BattLeDIM 2019 evaluation harness.

---

## 2. Design Principles

- **Real data only.** Zero mocked metrics, zero synthetic accuracy claims. All detection, localisation, and evaluation numbers come strictly from the BattLeDIM 2020 L-Town dataset (`L-Town.inp`, 2018 historical SCADA, 2019 evaluation SCADA, and official 2019 leak labels).
- **Separate batch evaluation from live replay.** Offline evaluation runs deterministically over the full 2019 dataset to compute honest benchmark metrics; the microservice pipeline replays 2019 telemetry as a live stream for operational demonstration.
- **No hardcoded values.** Ports, thresholds ($\alpha$), rolling window sizes, HMAC secrets, depot node IDs, replay speed, and file paths live in `.env` or config files.
- **Tolerate real-world uncertainty.** Because BattLeDIM includes up to 10% demand/pipe-parameter uncertainty and unlabelled background leaks in 2018, calibration uses robust statistics (Median + MAD) rather than assuming a leak-free training year.
- **Fail clearly.** Tampered payloads, invalid signatures, missing sensors, or EPANET solver errors produce structured logs and clear UI alerts—never silent failures.

---

## 3. Tech Stack & External Connections

### Tech Stack

| Layer | Finalized Choice | Why |
|---|---|---|
| **Core Language** | **Python 3.11+** | Best ecosystem for hydraulic simulation, graph algorithms, statistics, and async APIs |
| **Hydraulic Engine** | **WNTR** (Day-1 fallback: **EPyT**) | Loads `L-Town.inp`, runs nominal EPANET simulations, and exports directly to NetworkX; EPyT (by the BattLeDIM creators) is the native fallback if WNTR hits unsupported controls |
| **Graph & Routing** | **NetworkX** | Handles L-Town's 782 junctions cleanly for harmonic/Laplacian interpolation, edge residuals, and Dijkstra shortest-path routing |
| **Detection Engine** | **Edge-residual + rolling Median/MAD threshold** + **Hotelling's $T^2$ baseline** | Lightweight statistical adaptation of Garðarsson et al. (2022) without deep-learning overhead; Hotelling's $T^2$ (NumPy/SciPy) provides an honest non-graph comparison baseline |
| **Microservices / API** | **FastAPI** + Uvicorn | Async REST + WebSockets for live dashboard push, automatic OpenAPI docs, Pydantic v2 validation |
| **Message Queue** | **RabbitMQ** (`aio-pika`) | Decouples ingestion, detection, and alerting; built-in Management UI (`:15672`) visually proves message flow during demos |
| **Storage** | **Parquet** (PyArrow) + **PostgreSQL** (`asyncpg` / SQLAlchemy) | Parquet stores high-volume 5-minute SCADA time series and cached EPANET baselines fast; PostgreSQL stores alerts, repair routes, and security audit logs safely across containers |
| **Security Layer** | **HMAC-SHA256** (timestamp + nonce) + **Pydantic v2** + stateful spoof checks | Authentic SCADA gateway security: blocks forged payloads, replay attacks, out-of-range readings, flat-line/stuck sensors, and physically impossible pressure spikes |
| **Dashboard** | **Next.js (React + TypeScript)** + **Tailwind CSS** + **HTML5 Canvas** + **Apache ECharts** | Canvas renders 782 junctions and 905 pipes smoothly at 60 fps without SVG DOM lag; ECharts handles live pressure and residual time-series charts |
| **Packaging & Testing** | **Docker Compose** + **pytest** | One-command startup (`docker compose up`) for Review 2 demo; `pytest` for automated unit, security, and evaluation tests |

### External APIs & Network Connections

- **Runtime external APIs:** **None.** Once the dataset is downloaded, AquaGrid runs 100% offline with zero third-party API keys or cloud dependencies.
- **One-time setup download:** BattLeDIM 2020 dataset (~550 MB) from Zenodo (`doi: 10.5281/zenodo.4017659`) plus the official post-competition 2019 ground-truth leak labels CSV.
- **Internal interfaces:**
  - **RabbitMQ AMQP** (`telemetry.valid`, `alerts.leaks`) between microservices.
  - **PostgreSQL** for persistent events and security logs.
  - **FastAPI REST + WebSocket API** consumed by the Next.js dashboard (Section 7).
- **Optional stretch connection:** Telegram Bot API or generic Webhook URL for external alert push (disabled by default via `.env`).

---

## 4. System Architecture

AquaGrid has two cleanly separated execution paths sharing the same core `aquagrid_core` Python package:

### Path A — Offline Hydraulic Baseline & Batch Evaluation (Benchmark Truth)
```
L-Town.inp ──► [WNTR / EPyT Nominal Sim] ──► data/cache/expected_pressure.parquet
                                                          │
2018/2019 SCADA (.parquet) ──► [Batch Detector: Graph Residual + Hotelling T²]
                                                          │
2019 Ground-Truth Labels ──────────────────► [Evaluation Harness (300m rule)]
                                                          │
                                             data/reports/eval_summary.json
```

### Path B — Live Containerised Microservice Pipeline (2019 Replay Demo)
```
+---------------------------------------------------------------------------------+
|  Docker Compose Network                                                         |
|                                                                                 |
|  [SCADA Replayer]  (replays 2019 5-min rows, signs with HMAC-SHA256 + nonce)    |
|         │  HTTP POST /ingest  (+ optional Tamper Simulator injection)           |
|         ▼                                                                       |
|  [Ingestion Service (FastAPI)] ──► (invalid/spoofed) ──► [PostgreSQL:           |
|   1. HMAC + replay-window check                           security_audit_logs]  |
|   2. Pydantic schema & physical range check                                     |
|   3. Flat-line & spike spoof detector                                           |
|         │  AMQP publish: telemetry.valid                                        |
|         ▼                                                                       |
|  [RabbitMQ Broker]                                                              |
|         │  AMQP consume: telemetry.valid                                        |
|         ▼                                                                       |
|  [Detection Service (Python Worker)]                                            |
|   • Graph harmonic interpolation (33 sensors ──► 782 nodes)                     |
|   • Node residual r_i & edge residual r_uv = r_v - r_u                          |
|   • Rolling Median/MAD threshold + persistence check                            |
|   • Dijkstra shortest path from repair depot to flagged pipe                    |
|         │  AMQP publish: alerts.leaks                                           |
|         ▼                                                                       |
|  [Alerting & API Service (FastAPI)] ──► [PostgreSQL: leak_alerts, routes]       |
|         │  REST + WebSocket (/ws/live)                                          |
|         ▼                                                                       |
|  [Next.js Dashboard]                                                            |
|   L-Town Canvas Map | Live Charts | Security Feed | Batch Evaluation Scorecard  |
+---------------------------------------------------------------------------------+
```

---

## 5. Configuration (No Hardcoding)

### Root `.env` (shared by Docker Compose & Python services)

| Variable | Purpose | Example |
|---|---|---|
| `DATA_DIR` | Path to BattLeDIM raw & Parquet files | `./data` |
| `INP_FILE` | Path to L-Town EPANET model | `./data/raw/L-Town.inp` |
| `HYDRAULIC_ENGINE` | `wntr` or `epyt` | `wntr` |
| `ROLLING_WINDOW_STEPS` | Rolling window in 5-min steps (7 days = 2016) | `2016` |
| `THRESHOLD_ALPHA` | Robust threshold multiplier ($\alpha$) | `3.5` |
| `PERSISTENCE_STEPS` | Consecutive steps above threshold to trigger alarm | `3` |
| `EVAL_RADIUS_METERS` | BattLeDIM spatial true-positive radius | `300` |
| `DEPOT_NODE_ID` | Starting junction ID for Dijkstra repair routing | `n1` |
| `REPLAY_SPEED_FACTOR` | Speedup for 2019 live stream replay | `1440` |
| `HMAC_SECRET_KEY` | Shared secret for SCADA gateway authentication | `(generated)` |
| `REPLAY_MAX_SKEW_SEC` | Max allowed timestamp skew for replay protection | `30` |
| `PRESSURE_MIN_M`, `PRESSURE_MAX_M` | Physical plausibility bounds (meters of head) | `0.0`, `150.0` |
| `FLATLINE_STEPS` | Identical consecutive readings to flag a stuck sensor | `12` |
| `MAX_STEP_JUMP_M` | Max plausible 5-min pressure jump (meters) | `25.0` |
| `RABBITMQ_URL` | AMQP connection string | `amqp://guest:guest@rabbitmq:5672/` |
| `DATABASE_URL` | PostgreSQL connection string | `postgresql+asyncpg://...` |

### Frontend `frontend/.env.local`

| Variable | Purpose |
|---|---|
| `NEXT_PUBLIC_API_URL` | Alerting & API Service REST base URL |
| `NEXT_PUBLIC_INGEST_URL` | Ingestion Service URL (for Tamper Simulator demo) |
| `NEXT_PUBLIC_WS_URL` | WebSocket URL for live stream updates |

---

## 6. Features and How We Build Each

### Core Features (Must Build — Directly Maps to Review 1 Objectives)

#### F1. BattLeDIM Data Loader & Weighted Network Graph
- **What:** Ingests `L-Town.inp` and the 2018/2019 5-minute SCADA CSVs into fast Parquet files and builds the weighted L-Town graph.
- **How to build:**
  - `data_prep/prepare_battledim.py` parses `L-Town.inp` via WNTR (or EPyT fallback), extracting all 782 junctions with `(x, y)` coordinates, reservoirs/tanks, and all pipes with lengths and diameters.
  - Builds a NetworkX `Graph` where nodes = junctions and edges = pipes weighted by `length` (meters), and exports a lightweight `network_topology.json` for the frontend Canvas map.
  - Converts 2018 and 2019 SCADA CSVs (33 pressure sensors, 3 flow sensors, 1 tank-level sensor) into `data/processed/scada_2018.parquet` and `scada_2019.parquet` with verified sensor-to-node ID mapping.

#### F2. Cached Nominal Hydraulic Baseline (Expected Pressure)
- **What:** Produces the leak-free expected pressure $\hat{p}_i(t)$ at every junction without needing deep-learning training.
- **How to build:**
  - `data_prep/run_nominal_sim.py` runs an extended-period hydraulic simulation of `L-Town.inp` at 5-minute steps using WNTR (`EpanetSimulator`) or EPyT.
  - Caches the resulting nodal pressure matrix to `data/cache/expected_pressure.parquet` so both batch evaluation and live detection look up expected pressures in milliseconds.

#### F3. Graph Residual Leak Detector & Hotelling's $T^2$ Comparison Baseline
- **What:** Reconstructs full-network pressure from the 33 sensors, computes node and edge residuals, flags leaking pipes, and runs a non-graph statistical baseline for comparison.
- **How to build:**
  - **Graph Reconstruction:** `core/detector.py` solves harmonic interpolation on the weighted graph Laplacian ($L_{UU} p_U = -L_{UO} p_O$) where $O$ is the 33 observed sensor nodes and $U$ is the remaining unmonitored junctions. Pre-factorize $L_{UU}$ once with `scipy.sparse.linalg.factorized` so every 5-minute timestep reconstructs all 782 nodes in < 1 ms.
  - **Residuals:** Compute node residual $r_i(t) = \hat{p}_i(t) - p_i(t)$ and pipe (edge) residual $r_{uv}(t) = r_v(t) - r_u(t)$ for every pipe $(u, v)$.
  - **Robust Thresholding:** Compute rolling median $\tilde{\mu}_{uv}(t)$ and rolling MAD $\tilde{\sigma}_{uv}(t)$ over `ROLLING_WINDOW_STEPS` (default 7 days). Standardise score $z_{uv}(t) = |r_{uv}(t) - \tilde{\mu}_{uv}(t)| / (1.4826 \cdot \tilde{\sigma}_{uv}(t) + \epsilon)$. Raise an alarm if $z_{uv}(t) > \alpha$ for `PERSISTENCE_STEPS` consecutive ticks, flagging the pipe with the highest score.
  - **Comparison Baseline (Hotelling's $T^2$):** `core/hotelling.py` computes the multivariate $T^2$ statistic directly on the 33 sensor residuals using robust covariance estimation, providing an honest graph-vs-non-graph comparison.

#### F4. Honest Batch Evaluation Harness
- **What:** Scores both detectors strictly against the official BattLeDIM 2019 ground-truth leak labels.
- **How to build:**
  - `evaluation/evaluate_2019.py` runs the detector offline over `scada_2019.parquet` and compares every alarm against the labelled 2019 leak events.
  - Implements the official BattLeDIM spatial-temporal rule: an alarm is a **True Positive (TP)** if it fires during the leak's active window and the flagged pipe's midpoint is within **300 m** (shortest-path or Euclidean, clearly documented) of the true leaking pipe.
  - Computes **Precision**, **Recall (TPR)**, **False Positives (FP)**, and **Median Detection Delay**, saving results to `data/reports/eval_summary.json` for display on the dashboard and inclusion in the Review 2 report.

#### F5. Dijkstra Repair-Dispatch Routing
- **What:** Computes the shortest route along the L-Town network from a repair depot to any flagged pipe.
- **How to build:**
  - `core/routing.py` uses `nx.shortest_path` and `nx.shortest_path_length` on the length-weighted L-Town graph from `DEPOT_NODE_ID` to the closer endpoint of the flagged pipe.
  - Returns the ordered list of node IDs, `(x, y)` coordinates for map overlay, and total route distance in meters.

#### F6. Containerised Microservice Architecture (2019 Live Stream)
- **What:** Four independent Docker services communicating over RabbitMQ and PostgreSQL.
- **How to build:**
  - **Replayer (`services/replayer`):** Reads `scada_2019.parquet` row by row at `REPLAY_SPEED_FACTOR`, attaches UTC timestamp + nonce + HMAC-SHA256 signature, and POSTs to the Ingestion Service. Supports pause/resume/jump-to-leak-date via control endpoint.
  - **Ingestion Service (`services/ingestion`):** FastAPI app that runs the security layer (F7), logs rejected packets to PostgreSQL `security_audit_logs`, and publishes valid frames to RabbitMQ queue `telemetry.valid`.
  - **Detection Service (`services/detection`):** Async Python worker consuming `telemetry.valid`, running `aquagrid_core` residual detection + Dijkstra routing, and publishing leak events to `alerts.leaks` (plus live frame summaries).
  - **Alerting & API Service (`services/alerting_api`):** FastAPI app consuming `alerts.leaks`, persisting alerts to PostgreSQL `leak_alerts`, and broadcasting live frames + alerts + security events to the dashboard over WebSocket `/ws/live`.

#### F7. Ingestion Security Layer, STRIDE Model & Live Tampering Demo
- **What:** Protects the telemetry pipeline against spoofing, tampering, and replay attacks, with a live demo trigger for judges.
- **How to build:**
  - **Authentication & Replay Defense:** Verify `X-Signature` (HMAC-SHA256 over raw body + `X-Timestamp` + `X-Nonce`), reject if `|now - X-Timestamp| > REPLAY_MAX_SKEW_SEC`, and reject reused nonces (in-memory TTL set).
  - **Schema & Physical Plausibility:** Pydantic v2 validates sensor IDs and checks `PRESSURE_MIN_M <= value <= PRESSURE_MAX_M`.
  - **Stateful Spoof Checks:** Maintain a short per-sensor ring buffer in Ingestion to flag:
    - *Flat-line / stuck sensor:* zero variance across `FLATLINE_STEPS` consecutive readings.
    - *Impossible spike:* `|p(t) - p(t-1)| > MAX_STEP_JUMP_M`.
  - **Tamper Simulator:** An endpoint (`POST /api/demo/inject-tamper`) lets the dashboard send a forged signature, replayed timestamp, out-of-range value, or flat-lined sensor packet to Ingestion so judges see it rejected and logged live.
  - **STRIDE Document:** `docs/STRIDE_Threat_Model.md` mapping Spoofing, Tampering, Repudiation, Information Disclosure, Denial of Service, and Elevation of Privilege to concrete AquaGrid mitigations.

#### F8. Interactive Web Dashboard & LLD Documentation
- **What:** Next.js dashboard for live monitoring, tampering demo, and batch evaluation results, plus complete UML LLD docs.
- **How to build:**
  - **L-Town Canvas Map (`components/NetworkMap.tsx`):** Draws 782 nodes and 905 pipes on HTML5 Canvas with pan/zoom. Toggleable layers: *Flagged Pipe & Dijkstra Route*, *Node Residuals*, and *Estimated Pressure*.
  - **Live Charts (`components/TelemetryCharts.tsx`):** Apache ECharts showing (1) max pipe residual z-score vs threshold $\alpha$, and (2) expected vs observed pressure at the nearest sensor.
  - **Security Audit Panel (`components/SecurityPanel.tsx`):** Live stream of rejected/spoofed packets + one-click **Tamper Simulator** buttons (Bad Signature, Replay Attack, Flat-line Spoof, Out-of-Range).
  - **Evaluation Scorecard (`components/EvalScorecard.tsx`):** Renders the real 2019 batch evaluation metrics from `eval_summary.json` (Graph Residual vs Hotelling's $T^2$).
  - **LLD Docs:** `docs/LLD_Class_Diagram.md` and `docs/LLD_Sequence_Diagrams.md` (Mermaid diagrams for normal ingestion→alert flow and tampered-packet rejection flow).

---

### Stretch Features (Only After Core F1–F8 Are Verified)

| ID | Feature | How to Build |
|---|---|---|
| **S1** | Signature-matching localisation | Precompute unit-leak sensitivity vectors at the 33 sensors using WNTR/EPyT; rank suspect pipes by cosine similarity and compare against pure edge-residual localisation in `evaluate_2019.py`. |
| **S2** | Smart-meter demand fusion | Incorporate the 82 Area C smart-meter CSVs to refine demand patterns in that zone before running the nominal EPANET baseline. |
| **S3** | GNN pressure estimator | Optional PyTorch Geometric ChebNet/GCN module in `core/gnn_estimator.py` trained on 2018 data as a drop-in replacement for harmonic interpolation. |
| **S4** | Telegram / Webhook alerts | Optional async notifier in `services/alerting_api` triggered when `WEBHOOK_URL` is set in `.env`. |

---

## 7. API & Message Queue Reference

### Ingestion Service (`:8001`)
| Method | Endpoint | Purpose |
|---|---|---|
| `POST` | `/ingest` | Receive HMAC-signed 5-min SCADA telemetry frame; validate & publish to RabbitMQ |
| `GET` | `/health` | Container healthcheck |

### Alerting & API Service (`:8000`)
| Method | Endpoint | Purpose |
|---|---|---|
| `GET` | `/api/topology` | L-Town nodes, edges, sensor IDs, and depot node for Canvas rendering |
| `GET` | `/api/alerts` | Paginated list of detected leaks and Dijkstra routes from PostgreSQL |
| `GET` | `/api/security/logs` | Recent rejected/tampered packets from PostgreSQL |
| `GET` | `/api/evaluation` | Official 2019 batch evaluation metrics (`eval_summary.json`) |
| `POST` | `/api/replay/control` | Start, pause, reset, or jump the 2019 Replayer to a specific date |
| `POST` | `/api/demo/inject-tamper` | Trigger a simulated attack packet (`bad_hmac`, `replay`, `flatline`, `spike`) |
| `WS` | `/ws/live` | Real-time push of telemetry frames, residual scores, active alarms, routes, and security events |

### RabbitMQ Queues
| Queue | Producer | Consumer | Payload Summary |
|---|---|---|---|
| `telemetry.valid` | Ingestion | Detection | `{ timestamp, sensors: { node_id: pressure_m }, flow, tank }` |
| `alerts.leaks` | Detection | Alerting & API | `{ timestamp, pipe_id, z_score, route_nodes[], route_distance_m, top_suspects[] }` |

---

## 8. Project Folder Structure

```
aquagrid/
├── aquagrid_core/                  # Shared Python package (no web/queue dependencies)
│   ├── __init__.py
│   ├── config.py                   # Pydantic-settings loader from .env
│   ├── graph.py                    # L-Town.inp -> NetworkX graph + Laplacian solver
│   ├── hydraulics.py               # WNTR (with EPyT fallback) nominal simulator
│   ├── detector.py                 # Harmonic reconstruction, node/edge residuals, Median/MAD
│   ├── hotelling.py                # Hotelling's T² comparison baseline
│   ├── routing.py                  # Dijkstra shortest-path dispatch routing
│   └── security.py                 # HMAC-SHA256, replay check, plausibility & spoof checks
├── data_prep/
│   ├── download_instructions.md    # Zenodo BattLeDIM 2020 download & verification steps
│   ├── prepare_battledim.py        # CSV -> Parquet + network_topology.json
│   └── run_nominal_sim.py          # Offline EPANET run -> expected_pressure.parquet
├── evaluation/
│   ├── evaluate_2019.py            # Offline batch evaluation against 2019 ground-truth labels
│   └── metrics.py                  # BattLeDIM 300m spatial-temporal TP/FP/Recall/Delay logic
├── services/
│   ├── replayer/
│   │   ├── Dockerfile
│   │   └── main.py                 # Streams 2019 Parquet rows with HMAC signatures
│   ├── ingestion/
│   │   ├── Dockerfile
│   │   └── main.py                 # FastAPI: security checks -> RabbitMQ / Postgres logs
│   ├── detection/
│   │   ├── Dockerfile
│   │   └── main.py                 # RabbitMQ consumer -> aquagrid_core -> alerts.leaks
│   └── alerting_api/
│       ├── Dockerfile
│       ├── main.py                 # FastAPI REST + WebSocket + Postgres persistence
│       └── models.py               # SQLAlchemy tables (leak_alerts, security_audit_logs)
├── frontend/                       # Next.js (TypeScript + Tailwind CSS)
│   ├── app/
│   │   ├── layout.tsx
│   │   └── page.tsx                # Main AquaGrid operations dashboard
│   ├── components/
│   │   ├── NetworkMap.tsx          # HTML5 Canvas L-Town map (782 nodes, 905 pipes, routes)
│   │   ├── TelemetryCharts.tsx     # Apache ECharts (residual score + expected vs observed)
│   │   ├── SecurityPanel.tsx       # Audit log + Tamper Simulator buttons
│   │   ├── ReplayControls.tsx      # Play/Pause/Speed/Jump-to-date controls
│   │   └── EvalScorecard.tsx       # Real 2019 batch evaluation comparison table
│   ├── lib/
│   │   ├── api.ts
│   │   ├── ws.ts
│   │   └── types.ts
│   ├── Dockerfile
│   └── .env.local.example
├── tests/
│   ├── test_graph_and_routing.py
│   ├── test_detector.py
│   ├── test_security.py
│   └── test_evaluation_metrics.py
├── docs/
│   ├── STRIDE_Threat_Model.md
│   ├── LLD_Class_Diagram.md
│   └── LLD_Sequence_Diagrams.md
├── data/                           # Git-ignored (raw, processed Parquet, cache, reports)
├── docker-compose.yml
├── pyproject.toml
├── .env.example
└── README.md
```

---

## 9. Build Plan (Phases)

| Phase | Goal | Done When |
|---|---|---|
| **0. Day-1 Sanity Checks** | Download BattLeDIM (~550 MB), verify 2019 labels exist, test `L-Town.inp` in WNTR (or switch to EPyT) | 24-hour nominal simulation runs cleanly and all 33 sensor IDs match `L-Town.inp` |
| **1. Data & Baseline** | `prepare_battledim.py` + `run_nominal_sim.py` | `scada_2018.parquet`, `scada_2019.parquet`, `expected_pressure.parquet`, and `network_topology.json` generated |
| **2. Core Detector & Routing** | `graph.py`, `detector.py`, `hotelling.py`, `routing.py` | Unit tests pass; 1-year reconstruction runs in seconds |
| **3. Batch Evaluation** | `evaluate_2019.py` + threshold tuning | Real Precision, Recall, FP, and Median Delay generated for both Graph Residual and Hotelling's $T^2$ |
| **4. Security & Microservices** | `replayer`, `ingestion`, `detection`, `alerting_api`, RabbitMQ, Postgres | `docker compose up` streams 2019 data end-to-end; invalid/spoofed packets are blocked and logged |
| **5. Dashboard** | Next.js Canvas map, ECharts, Security Panel, Eval Scorecard | Live replay highlights flagged pipes, draws Dijkstra routes, and shows real-time tamper rejections |
| **6. Docs & Polish** | STRIDE threat model, UML LLD diagrams, pytest suite, viva rehearsal | All tests pass; full demo runs cleanly from a single `docker compose up` |

---

## 10. Testing Plan (`pytest`)

- **Graph & Routing tests:** Verify `L-Town.inp` loads 782 junctions, Laplacian matrix is solvable, and Dijkstra returns the exact shortest path on a known subgraph.
- **Detector tests:** Feed a synthetic pressure drop into a known pipe and assert the edge residual peaks on that pipe and triggers an alarm after `PERSISTENCE_STEPS`.
- **Evaluation metrics tests:** Verify the 300 m spatial-temporal matching logic correctly classifies TP, FP, FN, and duplicate alarms.
- **Security tests:** Send valid HMAC (expect 200), altered payload (expect 401), expired timestamp (expect 401), reused nonce (expect 401), negative pressure (expect 422), and 12 identical readings (expect flagged/rejected).

---

## 11. Running the Project

```bash
# 1. One-time data preparation (after downloading BattLeDIM into ./data/raw)
python3 -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
cp .env.example .env
python data_prep/prepare_battledim.py
python data_prep/run_nominal_sim.py

# 2. Run offline 2019 batch evaluation (generates real benchmark metrics)
python evaluation/evaluate_2019.py

# 3. Run automated test suite
pytest

# 4. Launch full microservice stack + dashboard
docker compose up --build
# Dashboard: http://localhost:3000
# API Docs:  http://localhost:8000/docs
# RabbitMQ:  http://localhost:15672
```

---

## 12. Demo Script (Review 2 Viva)

1. **Show real architecture:** Open RabbitMQ Management UI (`:15672`) and Docker Compose logs to prove independent services are running.
2. **Show the L-Town map:** Open the Next.js dashboard (`:3000`) displaying the real 782-junction L-Town network and 33 pressure sensors.
3. **Replay a known 2019 leak:** Use Replay Controls to jump near a documented 2019 leak event and press Play. Watch the residual chart cross the threshold $\alpha$, highlight the suspect pipe on the Canvas map, and draw the **Dijkstra repair route** from the depot.
4. **Live Security / Tampering Demo:** Click **Bad Signature**, **Replay Attack**, and **Flat-line Spoof** in the Security Panel. Show that the Ingestion Service rejects them, blocks them from reaching RabbitMQ, and logs them to PostgreSQL.
5. **Show Honest Benchmark Results:** Open the **Evaluation Scorecard** tab showing AquaGrid's real 2019 Precision, Recall, False Positives, and Detection Delay alongside Hotelling's $T^2$—clearly noting how they compare to the published BattLeDIM reference.

---

## 13. Key Concepts for Report & Viva

- **Why a graph instead of a flat sensor list:** With only 33 sensors across 782 junctions, graph topology lets us interpolate unmonitored junctions via the weighted graph Laplacian.
- **Why edge residuals ($r_{uv} = r_v - r_u$):** Leaks occur along pipes, not at junctions; differencing adjacent node residuals isolates the leaking pipe.
- **Why Median + MAD instead of Mean + Std:** BattLeDIM's 2018 data contains unlabelled background leaks and 10% demand/parameter uncertainty; robust statistics resist contamination.
- **Why HMAC-SHA256 + Nonce instead of JWT:** SCADA gateways are machine-to-machine telemetry emitters; HMAC with timestamp/nonce prevents spoofing and replay attacks (mapped directly to STRIDE).
- **SDG alignment:** Directly supports **SDG 6.4** (water-use efficiency), **SDG 9.1** (resilient, secured water infrastructure), and **SDG 12.2** (efficient use of freshwater resources).

---

## 14. Risks and Mitigations

| Risk | Mitigation |
|---|---|
| `L-Town.inp` fails to simulate in WNTR | Day-1 sanity check; switch `HYDRAULIC_ENGINE=epyt` (EPyT is built by the BattLeDIM authors). |
| Full-year 5-min EPANET simulation is slow | Run once offline and cache to `expected_pressure.parquet`. |
| High false-positive rate due to 10% uncertainty | Use Median + MAD thresholding, require `PERSISTENCE_STEPS` consecutive violations, and tune $\alpha$ honestly on 2018 before evaluating on 2019. |
| 2019 ground-truth labels missing from main Zenodo zip | Verify on Day 1; fetch the official post-competition 2019 labels CSV from the BattLeDIM repository/supplement. |
| SVG lag when rendering 782 nodes + 905 pipes live | Render the network map on HTML5 Canvas instead of React SVG nodes. |