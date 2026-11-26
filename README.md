# AquaGrid — Graph-Based Urban Water Leak Detection, Dispatch Routing & Secured SCADA Platform

> BMSIT&M — Department of Computer Science & Engineering | Societal Project (1BSOP308) | Batch 51, Section E | Guide: Prof. Sarfaraz Ahmed Somsagar

AquaGrid models an urban water distribution network as a weighted graph (`junctions = nodes`, `pipes = edges`), reconstructs unmonitored nodal pressures from sparse SCADA sensors via weighted Graph Laplacian interpolation, detects and localises leaking pipes using adaptive edge residuals, computes weighted Dijkstra repair routes, and secures telemetry ingestion against spoofing and tampering. Every evaluation metric is benchmarked honestly on the public **BattLeDIM 2020 (L-Town)** dataset with zero mock data and zero ground-truth model leakage (`L-TOWN_Real.inp` is hard-blocked in configuration and code).

---

## Verified L-Town Network & Benchmark Results (BattLeDIM 2020)

* **Nominal network (`L-TOWN.inp`):** `785` nodes (`782` junctions, `2` reservoirs, `1` tank `T1`), `909` links (`905` pipes, `1` pump, `3` valves), `43.1632 km` of pipe, `33` pressure sensors, `5`-minute SCADA cadence (`105,120` rows/year).
* **Zero-leakage evaluation protocol:** All calibration profiles, Median/MAD scales, and thresholds (`α`) are fit and selected **strictly on 2018** historical data (`14` leaks), then frozen and evaluated blindly on **2019** (`23` active leaks: `19` newly started in 2019 + `4` unfixed carryovers from 2018) using BattLeDIM's official spatial-temporal rule (`≤ 300 m` shortest pipe-network distance during the leak's active lifetime).

| Detector | Frozen α (2018) | TP / 23 | New 2019 TP / 19 | FP | Recall (TPR) | Precision | F1 Score |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **Adaptive Edge-Residual (AquaGrid Primary)** | 8.0 | **20** | **16** | 224 | **86.96%** | 8.20% | 0.1498 |
| **Adaptive Hotelling's T² (Comparison Baseline)** | 3.5 | 7 | 5 | 34 | 30.43% | 17.07% | 0.2188 |
| **Static Edge-Residual (Part 2a Ablation)** | 3.5 | 1 | 1 | 1 | 4.35% | 50.00% | 0.0800 |

* **Abrupt burst speed:** Major 2019 abrupt bursts (including `p827`, `p523`, `p142`, `p514`, `p331`, `p680`, `p710`) are detected within **1.9–10.9 hours** and localised within **108–254 m**.
* **Live 5-container parity:** Replaying the Jan 15–16, 2019 `p523` burst through the containerised stack (`Replayer → Ingestion → RabbitMQ → Detection → RabbitMQ → Alerting → PostgreSQL`) emits the exact same `p497` leak alert (`2019-01-16T01:20:00+00:00`, `z = 12.5511`) with Dijkstra repair route `n1 → n123` (`2034.713 m`, `40` hops).
* **Security layer:** Catches **7/7** STRIDE tampering attacks (`invalid_hmac`, `unauthorized_gateway`, `stale_timestamp`, `replay_nonce`, `out_of_range_pressure`, `impossible_spike`, `flatline_freeze`) with `0` rejected/spoofed packets entering RabbitMQ.

---

## Architecture & Documentation

* **5-Container Backend (`docker-compose.yml`):**
  * `aquagrid-postgres` (`:5432`) — PostgreSQL 16 (`security_audit_logs`, `leak_alerts`)
  * `aquagrid-rabbitmq` (`:5672`, Management UI `:15672`) — durable queues `telemetry.valid`, `telemetry.processed`, `alerts.leak`
  * `aquagrid-ingestion` (`:8001`) — FastAPI Ingestion Service + HMAC/replay/bounds/spoof security pipeline
  * `aquagrid-detection` (`:8002`) — FastAPI Detection Service + `StreamingEdgeDetector` + `RepairDispatchRouter`
  * `aquagrid-alerting` (`:8003`) — FastAPI Alerting & Dashboard API (REST + WebSocket `/ws/live`)
* **Frontend (`frontend/`):** Next.js 15 + TypeScript + Tailwind CSS with a 60 fps HTML5 Canvas L-Town map, live z-score & 33-sensor charts, BattLeDIM 2019 Scorecard, and live Security Tamper Simulator.
* **Design & Security Docs:**
  * [`docs/STRIDE_threat_model.md`](docs/STRIDE_threat_model.md) — STRIDE threat model mapped to implemented defenses
  * [`docs/LLD_diagrams.md`](docs/LLD_diagrams.md) — UML Class Diagram & 3 Sequence Diagrams

---

## Quick Start

### 1. Prerequisites & Dataset
* Python 3.11+, Node.js 20+, Docker Desktop
* Place the BattLeDIM 2020 files from Zenodo (`10.5281/zenodo.4017659`) in `data/raw/`.

### 2. Python Environment & Offline Pipeline (First Time)
```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env

python -m src.data.build_phase1b
python -m src.detection.run_phase2a
python -m src.evaluation.run_phase2b
python -m src.routing.run_phase3a
python -m src.security.run_phase3b
```

### 3. Start All 5 Backend Microservices (Docker Compose)
```powershell
docker compose up -d --build
docker compose ps
```

### 4. Start the Next.js Dashboard
```powershell
Copy-Item frontend\.env.local.example frontend\.env.local
Set-Location frontend
npm install
npm run dev
```
Open `http://localhost:3000` (and RabbitMQ Management UI at `http://localhost:15672`).

---

## Running Verification Tests

```powershell
# Backend test suite (83 tests, 0 warnings)
pytest -v

# Live 5-container Docker end-to-end verification
python -m src.services.verify_phase4a
python -m src.services.verify_phase4b

# Frontend typecheck, unit tests (12 tests) & production build
Set-Location frontend
npm run typecheck
npm test
npm run build
```

---

## Review 2 Live Demo Script (Viva)

1. **Microservice & Broker Proof:** Show `docker compose ps` (5 healthy containers) and open RabbitMQ Management UI (`:15672`) showing the three durable queues (`telemetry.valid`, `telemetry.processed`, `alerts.leak`).
2. **Live Burst Replay (`Live Monitor & Charts`):** Open `http://localhost:3000`, verify all 3 service health pills and `WS: connected`, then click **Replay Jan 2019 Burst**. Watch 80 real HMAC-signed frames stream live, the z-score curve cross `α = 8.0`, pipe `p497` light up in red, and the green dashed Dijkstra route (`n1 → n123`, `2034.7 m`, `40` hops) animate on the Canvas map.
3. **Interactive Map Layers & Routing:** Switch between `Leak Evidence`, `Node Residual`, and `Pressure Estimate`, then click any pipe on the 785-node L-Town map to show instant on-demand Dijkstra routing.
4. **Honest Benchmark Evidence (`BattLeDIM 2019 Scorecard`):** Switch to the Scorecard tab to walk judges through the zero-leakage 2018-to-2019 comparison (`86.96%` Adaptive Edge-Residual recall vs. `30.43%` Hotelling's T² vs. `4.35%` static ablation), including the 3 honestly reported missed leaks. Click **Route** on any matched leak to jump straight to its path on the map.
5. **Cybersecurity Defense (`Security & Tamper Demo`):** Switch to the Security tab and click **Run All 7 Attacks** (HMAC tampering, rogue gateway, stale timestamp, replay nonce, negative pressure, sudden spike, flat-line freeze). Show `queued=false` and the immediate PostgreSQL audit log updates while RabbitMQ receives zero tampered messages.
