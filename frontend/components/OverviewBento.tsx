"use client";

import {
  AlertTriangle,
  ArrowUpRight,
  BarChart3,
  Clock,
  Compass,
  Droplets,
  Gauge,
  Map as MapIcon,
  Network,
  Play,
  ShieldAlert,
  ShieldCheck,
} from "lucide-react";
import AquaGridLogo from "@/components/AquaGridLogo";
import type {
  DashboardTab,
  EvaluationReport,
  LeakAlert,
  LiveFrame,
  NetworkTopology,
  SecurityAuditSummary,
  ServiceHealthMap,
} from "@/lib/types";
import type { WsStatus } from "@/lib/useLiveStream";

interface OverviewBentoProps {
  topology: NetworkTopology | null;
  latestFrame: LiveFrame | null;
  alerts: LeakAlert[];
  evaluation: EvaluationReport | null;
  auditSummary: SecurityAuditSummary | null;
  health: ServiceHealthMap;
  wsStatus: WsStatus;
  replaying: boolean;
  onNavigate: (tab: DashboardTab) => void;
  onReplayBurst: () => void;
  onInspectLinkOnMap: (linkId: string) => void;
}

function formatPct(val: number | undefined): string {
  if (val === undefined || !Number.isFinite(val)) return "—";
  return `${(val * 100).toFixed(1)}%`;
}

export default function OverviewBento({
  topology,
  latestFrame,
  alerts,
  evaluation,
  auditSummary,
  health,
  wsStatus,
  replaying,
  onNavigate,
  onReplayBurst,
  onInspectLinkOnMap,
}: OverviewBentoProps) {
  const openAlerts = alerts.filter((a) => !a.acknowledged).length;
  const blockedThreats =
    (auditSummary?.status_counts.REJECTED ?? 0) +
    (auditSummary?.status_counts.FLAGGED_SPOOF ?? 0);
  const acceptedPackets = auditSummary?.status_counts.ACCEPTED ?? 0;

  const cmp = evaluation?.benchmark_2019_comparison;
  const edgeRecall = cmp?.adaptive_edge_residual.recall_tpr;
  const t2Recall = cmp?.adaptive_hotelling_t2.recall_tpr;
  const staticRecall = cmp?.static_edge_residual_part2a.recall_tpr;

  const summaryTiles = [
    {
      label: "Pipe Network",
      value: topology ? `${topology.num_nodes}` : "—",
      sub: topology ? `${topology.num_edges} links · ${topology.total_pipe_length_km} km` : "Loading",
      bg: "bg-[#EED2A5]",
      icon: Network,
      tab: "live" as DashboardTab,
    },
    {
      label: "Pressure Sensors",
      value: topology ? `${topology.num_sensors}` : "—",
      sub: "5-min SCADA cadence",
      bg: "bg-[#A6C5ED]",
      icon: Gauge,
      tab: "live" as DashboardTab,
    },
    {
      label: "2019 Recall",
      value: formatPct(edgeRecall),
      sub: cmp
        ? `${cmp.adaptive_edge_residual.tp} of ${cmp.adaptive_edge_residual.tp + cmp.adaptive_edge_residual.fn} active leaks`
        : "Loading",
      bg: "bg-[#C7A6EE]",
      icon: BarChart3,
      tab: "scorecard" as DashboardTab,
    },
    {
      label: "Open Alerts",
      value: `${openAlerts}`,
      sub: `${alerts.length} persisted total`,
      bg: "bg-[#E8B8A2]",
      icon: AlertTriangle,
      tab: "live" as DashboardTab,
    },
    {
      label: "Threats Blocked",
      value: `${blockedThreats}`,
      sub: `${acceptedPackets} verified packets`,
      bg: "bg-[#E8A4E0]",
      icon: ShieldAlert,
      tab: "security" as DashboardTab,
    },
    {
      label: "Peak Edge Score",
      value: latestFrame ? latestFrame.max_score.toFixed(2) : "—",
      sub: latestFrame?.top_link_id
        ? `Pipe ${latestFrame.top_link_id} · α ${latestFrame.alpha.toFixed(1)}`
        : "Awaiting live stream",
      bg: "bg-[#EEA7B8]",
      icon: Droplets,
      tab: "live" as DashboardTab,
    },
  ];

  const comparisonRows = [
    {
      name: "Adaptive Edge-Residual",
      barColor: "bg-[#C7A6EE]",
      recall: edgeRecall ?? 0,
      tp: cmp ? `${cmp.adaptive_edge_residual.tp}/23` : "—",
      fp: cmp ? `${cmp.adaptive_edge_residual.fp}` : "—",
      alpha: cmp?.adaptive_edge_residual.alpha?.toFixed(1) ?? "—",
    },
    {
      name: "Adaptive Hotelling T²",
      barColor: "bg-[#A6C5ED]",
      recall: t2Recall ?? 0,
      tp: cmp ? `${cmp.adaptive_hotelling_t2.tp}/23` : "—",
      fp: cmp ? `${cmp.adaptive_hotelling_t2.fp}` : "—",
      alpha: cmp?.adaptive_hotelling_t2.alpha?.toFixed(1) ?? "—",
    },
    {
      name: "Static Edge Baseline",
      barColor: "bg-[#EEA7B8]",
      recall: staticRecall ?? 0,
      tp: cmp ? `${cmp.static_edge_residual_part2a.tp}/23` : "—",
      fp: cmp ? `${cmp.static_edge_residual_part2a.fp}` : "—",
      alpha: cmp?.static_edge_residual_part2a.alpha?.toFixed(1) ?? "—",
    },
  ];

  const recentAlerts = alerts.slice(0, 4);

  return (
    <div className="space-y-5">
      {/* Slim Top Status Strip (matching reference header strip) */}
      <section className="flex flex-wrap items-center justify-between gap-4 px-1">
        <div>
          <h1 className="text-xl font-bold tracking-tight text-[#171615] sm:text-2xl">
            Network Overview
          </h1>
          <p className="text-xs text-[#6F6A63]">
            Live telemetry, leak localization, repair dispatch, and ingestion security
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-3">
          {[
            { name: "Ingestion", port: ":8001", ok: health.ingestion, pill: "bg-[#EED2A5]" },
            { name: "Detection", port: ":8002", ok: health.detection, pill: "bg-[#C7A6EE]" },
            { name: "Alerting", port: ":8003", ok: health.alerting, pill: "bg-[#A6C5ED]" },
          ].map((svc) => (
            <div
              key={svc.name}
              className="flex items-center gap-2.5 rounded-full border border-[#E6E0D6] bg-[#FCFBF8] px-3.5 py-1.5"
            >
              <span
                className={`h-2 w-2 rounded-full ${svc.ok ? "bg-[#2F855A]" : "bg-[#C53030]"}`}
              />
              <span className="text-xs font-semibold text-[#171615]">{svc.name}</span>
              <span className={`rounded-full px-2 py-0.5 font-mono text-[10px] font-semibold text-[#171615] ${svc.pill}`}>
                {svc.port}
              </span>
            </div>
          ))}
        </div>
      </section>

      {/* Main 2-Column Asymmetric Bento Grid */}
      <div className="grid grid-cols-1 gap-5 xl:grid-cols-[minmax(0,1fr)_340px]">
        {/* Left Main Area */}
        <div className="space-y-5">
          {/* 3x2 Pastel Network Summary Card */}
          <section className="rounded-[24px] border border-[#E6E0D6] bg-[#FCFBF8] p-5 shadow-[0_2px_12px_rgba(23,22,21,0.04)]">
            <div className="mb-4 flex items-center justify-between">
              <div className="flex items-center gap-2.5">
                <span className="flex h-8 w-8 items-center justify-center rounded-full bg-[#171615] text-[#FCFBF8]">
                  <Network className="h-4 w-4"/>
                </span>
                <h2 className="text-sm font-bold text-[#171615]">Network Summary</h2>
              </div>
              <button
                type="button"
                onClick={() => onNavigate("live")}
                className="inline-flex items-center gap-1 rounded-full border border-[#E6E0D6] px-3 py-1 text-xs font-medium text-[#171615] transition hover:bg-[#F2EEE6]"
              >
                Open Map
                <ArrowUpRight className="h-3.5 w-3.5"/>
              </button>
            </div>

            <div className="grid grid-cols-1 gap-3.5 sm:grid-cols-2 lg:grid-cols-3">
              {summaryTiles.map((tile) => {
                const Icon = tile.icon;
                return (
                  <button
                    key={tile.label}
                    type="button"
                    onClick={() => onNavigate(tile.tab)}
                    className={`group flex flex-col justify-between rounded-[20px] p-4 text-left transition hover:-translate-y-0.5 ${tile.bg}`}
                  >
                    <div className="flex items-center justify-between">
                      <span className="inline-flex items-center gap-2 text-xs font-semibold text-[#171615]">
                        <span className="flex h-7 w-7 items-center justify-center rounded-full bg-[#171615]/10">
                          <Icon className="h-3.5 w-3.5 text-[#171615]"/>
                        </span>
                        {tile.label}
                      </span>
                      <span className="flex h-7 w-7 items-center justify-center rounded-full bg-[#FCFBF8]/60 text-[#171615] transition group-hover:bg-[#FCFBF8]">
                        <ArrowUpRight className="h-3.5 w-3.5"/>
                      </span>
                    </div>

                    <div className="mt-5">
                      <div className="font-mono text-2xl font-bold tracking-tight text-[#171615]">
                        {tile.value}
                      </div>
                      <div className="mt-1 font-mono text-[11px] text-[#171615]/75">
                        {tile.sub}
                      </div>
                    </div>
                  </button>
                );
              })}
            </div>
          </section>

          {/* Bottom 2-Card Row: Detector Comparison + Recent Leak Alerts */}
          <div className="grid grid-cols-1 gap-5 lg:grid-cols-2">
            {/* Detector Comparison Card */}
            <section className="rounded-[24px] border border-[#E6E0D6] bg-[#FCFBF8] p-5 shadow-[0_2px_12px_rgba(23,22,21,0.04)]">
              <div className="mb-4 flex items-center justify-between">
                <div className="flex items-center gap-2.5">
                  <span className="flex h-8 w-8 items-center justify-center rounded-full bg-[#171615] text-[#FCFBF8]">
                    <BarChart3 className="h-4 w-4"/>
                  </span>
                  <h2 className="text-sm font-bold text-[#171615]">2019 Detector Performance</h2>
                </div>
                <button
                  type="button"
                  onClick={() => onNavigate("scorecard")}
                  className="flex h-8 w-8 items-center justify-center rounded-full border border-[#E6E0D6] text-[#171615] transition hover:bg-[#F2EEE6]"
                  aria-label="Open full scorecard"
                >
                  <ArrowUpRight className="h-4 w-4"/>
                </button>
              </div>

              <div className="space-y-4">
                {comparisonRows.map((row) => (
                  <div
                    key={row.name}
                    className="rounded-2xl border border-[#ECE7DE] bg-[#F7F4EE]/70 p-3.5"
                  >
                    <div className="flex items-center justify-between text-xs">
                      <span className="font-semibold text-[#171615]">{row.name}</span>
                      <span className="font-mono font-bold text-[#171615]">
                        {formatPct(row.recall)}
                      </span>
                    </div>
                    <div className="mt-2 h-2.5 w-full overflow-hidden rounded-full bg-[#E6E0D6]">
                      <div
                        className={`h-full rounded-full ${row.barColor}`}
                        style={{ width: `${Math.max(4, Math.round(row.recall * 100))}%` }}
                      />
                    </div>
                    <div className="mt-2.5 grid grid-cols-3 gap-2 font-mono text-[11px] text-[#6F6A63]">
                      <div>
                        <span className="block text-[10px]">Matched</span>
                        <span className="font-semibold text-[#171615]">{row.tp}</span>
                      </div>
                      <div>
                        <span className="block text-[10px]">False Pos</span>
                        <span className="font-semibold text-[#171615]">{row.fp}</span>
                      </div>
                      <div>
                        <span className="block text-[10px]">Threshold α</span>
                        <span className="font-semibold text-[#171615]">{row.alpha}</span>
                      </div>
                    </div>
                  </div>
                ))}
              </div>
            </section>

            {/* Recent Leak Alerts Card */}
            <section className="rounded-[24px] border border-[#E6E0D6] bg-[#FCFBF8] p-5 shadow-[0_2px_12px_rgba(23,22,21,0.04)]">
              <div className="mb-4 flex items-center justify-between">
                <div className="flex items-center gap-2.5">
                  <span className="flex h-8 w-8 items-center justify-center rounded-full bg-[#171615] text-[#FCFBF8]">
                    <AlertTriangle className="h-4 w-4"/>
                  </span>
                  <h2 className="text-sm font-bold text-[#171615]">Recent Leak Alerts</h2>
                </div>
                <button
                  type="button"
                  onClick={() => onNavigate("live")}
                  className="flex h-8 w-8 items-center justify-center rounded-full border border-[#E6E0D6] text-[#171615] transition hover:bg-[#F2EEE6]"
                  aria-label="Inspect alerts on map"
                >
                  <ArrowUpRight className="h-4 w-4"/>
                </button>
              </div>

              {recentAlerts.length === 0 ? (
                <div className="flex h-56 flex-col items-center justify-center rounded-2xl border border-dashed border-[#DFD8CC] bg-[#F7F4EE]/50 p-6 text-center">
                  <p className="text-xs font-semibold text-[#171615]">No alerts recorded yet</p>
                  <p className="mt-1 text-xs text-[#6F6A63]">
                    Run the 2019 burst replay to stream real telemetry and trigger dispatch routing.
                  </p>
                  <button
                    type="button"
                    onClick={onReplayBurst}
                    disabled={replaying}
                    className="mt-3 inline-flex items-center gap-1.5 rounded-full bg-[#171615] px-4 py-1.5 text-xs font-semibold text-[#FCFBF8]"
                  >
                    <Play className="h-3 w-3"/>
                    Replay Burst
                  </button>
                </div>
              ) : (
                <div className="space-y-2.5">
                  {recentAlerts.map((alert) => (
                    <div
                      key={alert.id}
                      className="flex items-center justify-between gap-3 rounded-2xl border border-[#ECE7DE] bg-[#F7F4EE]/70 p-3"
                    >
                      <div className="min-w-0">
                        <div className="flex items-center gap-2 font-mono text-xs">
                          <span className="font-bold text-[#171615]">
                            Pipe {alert.flagged_link_id}
                          </span>
                          <span className="text-[#6F6A63]">z = {alert.score.toFixed(2)}</span>
                        </div>
                        <div className="mt-0.5 truncate font-mono text-[11px] text-[#6F6A63]">
                          {alert.reading_timestamp.replace("T", " ").replace("+00:00", " UTC")}
                        </div>
                      </div>

                      <div className="flex shrink-0 items-center gap-2">
                        <span
                          className={`rounded-full px-2.5 py-0.5 font-mono text-[10px] font-semibold text-[#171615] ${
                            alert.acknowledged ? "bg-[#A6C5ED]" : "bg-[#EEA7B8]"
                          }`}
                        >
                          {alert.acknowledged ? "Acknowledged" : "Active"}
                        </span>
                        <button
                          type="button"
                          onClick={() => onInspectLinkOnMap(alert.flagged_link_id)}
                          className="flex h-7 w-7 items-center justify-center rounded-full border border-[#E6E0D6] bg-[#FCFBF8] text-[#171615] transition hover:bg-[#171615] hover:text-[#FCFBF8]"
                          aria-label={`Route to ${alert.flagged_link_id}`}
                        >
                          <Compass className="h-3.5 w-3.5"/>
                        </button>
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </section>
          </div>
        </div>

        {/* Right Profile & Detailed Information Rail */}
        <aside className="space-y-5">
          {/* Network Identity Card */}
          <section className="rounded-[24px] border border-[#E6E0D6] bg-[#FCFBF8] p-5 text-center shadow-[0_2px_12px_rgba(23,22,21,0.04)]">
            <div className="mx-auto flex h-20 w-20 items-center justify-center rounded-full bg-[#F2EEE6]">
              <AquaGridLogo className="h-12 w-12"/>
            </div>
            <h2 className="mt-3 text-base font-bold text-[#171615]">L-Town Distribution Grid</h2>
            <p className="mt-0.5 text-xs text-[#6F6A63]">
              Nominal Hydraulic Graph · Depot {topology?.depot_node_id ?? "n1"}
            </p>

            <div className="mt-4 flex items-center justify-center gap-2">
              <button
                type="button"
                onClick={onReplayBurst}
                disabled={replaying}
                title="Replay Jan 2019 Burst"
                className="flex h-9 w-9 items-center justify-center rounded-full bg-[#171615] text-[#FCFBF8] transition hover:bg-[#2F2D2B] disabled:opacity-60"
              >
                <Play className="h-4 w-4"/>
              </button>
              <button
                type="button"
                onClick={() => onNavigate("live")}
                title="Open Live Map"
                className="flex h-9 w-9 items-center justify-center rounded-full border border-[#E6E0D6] bg-[#F7F4EE] text-[#171615] transition hover:bg-[#EED2A5]"
              >
                <MapIcon className="h-4 w-4"/>
              </button>
              <button
                type="button"
                onClick={() => onNavigate("scorecard")}
                title="Open 2019 Scorecard"
                className="flex h-9 w-9 items-center justify-center rounded-full border border-[#E6E0D6] bg-[#F7F4EE] text-[#171615] transition hover:bg-[#C7A6EE]"
              >
                <BarChart3 className="h-4 w-4"/>
              </button>
              <button
                type="button"
                onClick={() => onNavigate("security")}
                title="Open Security Panel"
                className="flex h-9 w-9 items-center justify-center rounded-full border border-[#E6E0D6] bg-[#F7F4EE] text-[#171615] transition hover:bg-[#E8A4E0]"
              >
                <ShieldCheck className="h-4 w-4"/>
              </button>
            </div>
          </section>

          {/* Detailed Specifications Card */}
          <section className="rounded-[24px] border border-[#E6E0D6] bg-[#FCFBF8] p-5 shadow-[0_2px_12px_rgba(23,22,21,0.04)]">
            <div className="mb-4 flex items-center gap-2.5">
              <span className="flex h-8 w-8 items-center justify-center rounded-full bg-[#171615] text-[#FCFBF8]">
                <Clock className="h-4 w-4"/>
              </span>
              <h2 className="text-sm font-bold text-[#171615]">Detailed Information</h2>
            </div>

            <dl className="divide-y divide-[#EFECE4] text-xs">
              {[
                { label: "Nominal Model", value: topology?.inp_file ?? "L-TOWN.inp" },
                { label: "Repair Depot", value: topology?.depot_node_id ?? "n1" },
                {
                  label: "Spatial Radius",
                  value: evaluation ? `${evaluation.config.battledim_max_distance_m} m` : "300 m",
                },
                {
                  label: "Adaptive Window",
                  value: evaluation
                    ? `${evaluation.config.adaptive_short_window_hours}h vs ${evaluation.config.adaptive_baseline_window_hours}h`
                    : "24h vs 168h",
                },
                {
                  label: "Latest Reading",
                  value: latestFrame
                    ? latestFrame.reading_timestamp.replace("T", " ").slice(0, 16)
                    : "Idle",
                },
                { label: "Live Stream", value: wsStatus },
              ].map((item) => (
                <div key={item.label} className="flex items-center justify-between py-2.5">
                  <dt className="text-[#6F6A63]">{item.label}</dt>
                  <dd className="font-mono font-semibold text-[#171615]">{item.value}</dd>
                </div>
              ))}
            </dl>
          </section>
        </aside>
      </div>
    </div>
  );
}
