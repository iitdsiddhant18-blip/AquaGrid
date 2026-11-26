export interface BuildPhaseItem {
  id: string;
  step: string;
  title: string;
  subtitle: string;
  shellPath: string;
  command: string;
  statusTag: string;
  accentHex: string;
  terminalLines: {
    kind: "info" | "metric" | "ok" | "alert";
    text: string;
  }[];
  artifacts: string[];
}

export const BUILD_PHASES: BuildPhaseItem[] = [
  {
    id: "phase-01",
    step: "01",
    title: "Hydraulic Graph & Baseline",
    subtitle: "Parse nominal topology and converge steady-state pressure profiles",
    shellPath: "~/aquagrid/phase-01",
    command: "python -m src.data.build_phase1b",
    statusTag: "21 tests verified",
    accentHex: "#38BDF8",
    terminalLines: [
      { kind: "info", text: "[graph] loaded L-TOWN.inp :: 785 nodes (782 junctions, 2 reservoirs, 1 tank)" },
      { kind: "info", text: "[graph] 909 links (905 pipes, 1 pump, 3 valves) :: 43.1632 km :: connected=true" },
      { kind: "metric", text: "[scada] 33 pressure sensors matched :: 105,120 5-min ticks/year :: NaNs=0" },
      { kind: "metric", text: "[baseline] 3-week nominal solve converged :: max_diff=0.000084 m (0.084 mm)" },
      { kind: "ok", text: "[align] verified phase offsets :: year_2018=0 (RMSE 0.1972 m) :: year_2019=6" },
      { kind: "ok", text: "[guard] L-TOWN_Real.inp hard-blocked across config and loader" },
    ],
    artifacts: ["Weighted NetworkX Graph", "Float32 Parquet Store", "Nominal Weekly Baseline"],
  },
  {
    id: "phase-02",
    step: "02",
    title: "Adaptive Residual Detection",
    subtitle: "Reconstruct unmonitored pressures and isolate leaking pipes",
    shellPath: "~/aquagrid/phase-02",
    command: "python -m src.evaluation.run_phase2b",
    statusTag: "40 tests verified",
    accentHex: "#A78BFA",
    terminalLines: [
      { kind: "info", text: "[laplacian] harmonic operator solved :: 858 observable edges, 51 dead-ends masked" },
      { kind: "info", text: "[calibrate] 24h vs 168h adaptive delta fit strictly on 2018 historical data" },
      { kind: "metric", text: "[2018-select] frozen thresholds :: edge_alpha=8.0 :: hotelling_t2_alpha=3.5" },
      { kind: "ok", text: "[2019-blind] adaptive edge-residual :: 20/23 active leaks (86.96% recall)" },
      { kind: "metric", text: "[2019-new] 16/19 new 2019 bursts :: abrupt burst delay 1.9h - 10.9h" },
      { kind: "info", text: "[ablation] Hotelling T2=30.43% (7/23) :: static residual=4.35% (1/23)" },
    ],
    artifacts: ["Harmonic Edge Residuals", "Hotelling T2 Baseline", "300m Benchmark Harness"],
  },
  {
    id: "phase-03",
    step: "03",
    title: "Dispatch Routing & Ingestion Defense",
    subtitle: "Compute shortest crew routes and block forged telemetry",
    shellPath: "~/aquagrid/phase-03",
    command: "python -m src.routing.run_phase3a && python -m src.security.run_phase3b",
    statusTag: "60 tests verified",
    accentHex: "#34D399",
    terminalLines: [
      { kind: "info", text: "[dijkstra] depot=n1 :: 244 flagged alerts routed in 0.373 s" },
      { kind: "metric", text: "[dispatch] distance min=138.8 m :: median=1885.4 m :: max=3693.5 m" },
      { kind: "info", text: "[security] canonical HMAC-SHA256 + bounded TTL nonce cache active" },
      { kind: "alert", text: "[tamper-suite] 7/7 attacks caught :: HMAC, gateway, skew, replay, range, spike, flatline" },
      { kind: "ok", text: "[prv-audit] sensor n215 PRV constant-head zone isolated :: 0 false rejections" },
      { kind: "ok", text: "[stride] full 6-category threat model documented and verified" },
    ],
    artifacts: ["Weighted Dijkstra Router", "HMAC + Nonce Guard", "STRIDE Threat Model"],
  },
  {
    id: "phase-04",
    step: "04",
    title: "Distributed Event Pipeline",
    subtitle: "Decouple live telemetry, detection, routing, and persistence",
    shellPath: "~/aquagrid/phase-04",
    command: "python -m src.services.verify_phase4b",
    statusTag: "80 tests verified",
    accentHex: "#F59E0B",
    terminalLines: [
      { kind: "info", text: "[containers] 5/5 services healthy :: ingestion, detection, alerting, broker, store" },
      { kind: "info", text: "[replay] streaming 80 signed Jan 15-16 2019 frames (p523 burst window)" },
      { kind: "ok", text: "[gate] 80/80 accepted :: 0 rejected/spoofed packets entered telemetry queue" },
      { kind: "alert", text: "[alert] 2019-01-16 01:20 UTC :: pipe p497 flagged :: z=12.5511 (batch parity)" },
      { kind: "ok", text: "[route] n1 -> n123 :: 2034.713 m :: 40 hops :: persisted and broadcast live" },
    ],
    artifacts: ["5 Containerized Services", "Durable Event Queues", "Live WebSocket Fan-Out"],
  },
  {
    id: "phase-05",
    step: "05",
    title: "Interactive Operations Workspace",
    subtitle: "Render 785-node canvas maps, charts, scorecards, and live tamper controls",
    shellPath: "~/aquagrid/phase-05",
    command: "npm run typecheck && npm test && npm run build",
    statusTag: "83 backend + 24 UI tests",
    accentHex: "#F472B6",
    terminalLines: [
      { kind: "info", text: "[canvas] HiDPI HTML5 map :: 785 nodes, 909 pipes, 3 live diagnostic layers" },
      { kind: "info", text: "[charts] rolling edge z-score curve + 33-sensor pressure selector" },
      { kind: "metric", text: "[scorecard] blind 2019 comparison table + one-click dispatch route jump" },
      { kind: "metric", text: "[console] dual light/dark Bento workspace + live 7-attack tamper trigger" },
      { kind: "ok", text: "[lld] UML class diagram + 3 sequence diagrams verified :: zero regressions" },
    ],
    artifacts: ["60 fps L-Town Canvas", "Live Telemetry Charts", "Dual-Theme Console"],
  },
];

export function clampUnit(value: number): number {
  if (!Number.isFinite(value)) return 0;
  return Math.max(0, Math.min(1, value));
}

/** Compute normalized scroll progress [0, 1] across a scrollable section container. */
export function computeSectionScrollProgress(
  sectionTopPx: number,
  sectionHeightPx: number,
  viewportHeightPx: number
): number {
  const scrollableDistance = sectionHeightPx - viewportHeightPx;
  if (scrollableDistance <= 1) {
    return sectionTopPx <= 0 ? 1 : 0;
  }
  return clampUnit(-sectionTopPx / scrollableDistance);
}

/** Map normalized scroll progress [0, 1] deterministically to an active phase index [0, totalPhases - 1]. */
export function computeActivePhaseIndex(progress: number, totalPhases: number): number {
  if (totalPhases < 1) {
    throw new Error(`totalPhases must be >= 1, got ${totalPhases}`);
  }
  const clamped = clampUnit(progress);
  const idx = Math.floor(clamped * totalPhases);
  return Math.min(totalPhases - 1, Math.max(0, idx));
}
