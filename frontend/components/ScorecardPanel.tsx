"use client";

import { useEffect, useState } from "react";
import { Award, CheckCircle2, Compass, RefreshCw, XCircle } from "lucide-react";
import { fetchEvaluationReport } from "@/lib/api";
import type { BenchmarkMetricsRow, EvaluationReport } from "@/lib/types";

interface ScorecardPanelProps {
  onInspectLinkOnMap: (linkId: string) => void;
}

function pct(v: number): string {
  return `${(v * 100).toFixed(2)}%`;
}

export default function ScorecardPanel({ onInspectLinkOnMap }: ScorecardPanelProps) {
  const [report, setReport] = useState<EvaluationReport | null>(null);
  const [loading, setLoading] = useState<boolean>(true);
  const [error, setError] = useState<string | null>(null);

  const load = async () => {
    setLoading(true);
    setError(null);
    try {
      const data = await fetchEvaluationReport();
      setReport(data);
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "Failed to load evaluation report."
      );
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    void load();
  }, []);

  if (loading) {
    return (
      <div className="flex h-64 items-center justify-center rounded-[24px] border border-[#E6E0D6] bg-[#FCFBF8] font-mono text-xs text-[#6F6A63]">
        Loading evaluation scorecard...
      </div>
    );
  }

  if (error || !report) {
    return (
      <div className="flex items-center justify-between rounded-[24px] border border-[#F0D5D8] bg-[#FCEEEF] p-5 text-xs text-[#8E2A35]">
        <span className="font-mono">{error ?? "Evaluation report unavailable."}</span>
        <button
          type="button"
          onClick={() => void load()}
          className="inline-flex items-center gap-1.5 rounded-full bg-[#8E2A35] px-3.5 py-1.5 font-semibold text-white"
        >
          <RefreshCw className="h-3.5 w-3.5"/>
          Retry
        </button>
      </div>
    );
  }

  const cmp = report.benchmark_2019_comparison;
  const rows: {
    name: string;
    role: string;
    pill: string;
    data: BenchmarkMetricsRow;
    highlight?: boolean;
  }[] = [
    {
      name: "Adaptive Edge-Residual",
      role: "Primary Graph Detector",
      pill: "bg-[#C7A6EE]",
      data: cmp.adaptive_edge_residual,
      highlight: true,
    },
    {
      name: "Adaptive Hotelling T²",
      role: "Sensor Baseline",
      pill: "bg-[#A6C5ED]",
      data: cmp.adaptive_hotelling_t2,
    },
    {
      name: "Static Edge-Residual",
      role: "Ablation Baseline",
      pill: "bg-[#EED2A5]",
      data: cmp.static_edge_residual_part2a,
    },
  ];

  const matched = report.detailed_2019_adaptive_edge_residual.matched_leaks;
  const missed = report.detailed_2019_adaptive_edge_residual.missed_leaks;

  return (
    <div className="space-y-5">
      {/* Header Banner */}
      <section className="rounded-[24px] border border-[#E6E0D6] bg-[#FCFBF8] p-5 shadow-[0_2px_12px_rgba(23,22,21,0.04)]">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-3">
            <span className="flex h-9 w-9 items-center justify-center rounded-full bg-[#171615] text-[#FCFBF8]">
              <Award className="h-4 w-4"/>
            </span>
            <div>
              <h1 className="text-base font-bold text-[#171615]">
                BattLeDIM 2020 Blind Evaluation (2019)
              </h1>
              <p className="text-xs text-[#6F6A63]">{report.protocol}</p>
            </div>
          </div>
          <span className="rounded-full bg-[#EED2A5] px-3 py-1 font-mono text-[11px] font-semibold text-[#171615]">
            Radius ≤ {report.config.battledim_max_distance_m} m
          </span>
        </div>
      </section>

      {/* Detector Comparison Table */}
      <section className="overflow-hidden rounded-[24px] border border-[#E6E0D6] bg-[#FCFBF8] shadow-[0_2px_12px_rgba(23,22,21,0.04)]">
        <div className="border-b border-[#EFECE4] px-5 py-3.5">
          <h2 className="text-sm font-bold text-[#171615]">Detector Comparison</h2>
        </div>
        <div className="no-scrollbar overflow-x-auto">
          <table className="w-full text-left font-mono text-xs">
            <thead className="border-b border-[#EFECE4] bg-[#F7F4EE] text-[11px] text-[#6F6A63]">
              <tr>
                <th className="px-5 py-3 font-sans font-semibold">Detector</th>
                <th className="px-3 py-3">α</th>
                <th className="px-3 py-3">TP / 23</th>
                <th className="px-3 py-3">New 2019 / 19</th>
                <th className="px-3 py-3">FP</th>
                <th className="px-3 py-3">Recall</th>
                <th className="px-3 py-3">Precision</th>
                <th className="px-3 py-3">F1</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-[#EFECE4]">
              {rows.map((r) => (
                <tr
                  key={r.name}
                  className={
                    r.highlight ? "bg-[#F7F4EE]/80" : "hover:bg-[#F7F4EE]/50"
                  }
                >
                  <td className="px-5 py-3.5 font-sans">
                    <div className="flex items-center gap-2">
                      <span className="font-bold text-[#171615]">{r.name}</span>
                      <span
                        className={`rounded-full px-2 py-0.5 text-[10px] font-semibold text-[#171615] ${r.pill}`}
                      >
                        {r.role}
                      </span>
                    </div>
                  </td>
                  <td className="px-3 py-3.5">{r.data.alpha?.toFixed(1) ?? "—"}</td>
                  <td className="px-3 py-3.5 font-bold text-[#245A36]">
                    {r.data.tp} / {r.data.tp + r.data.fn}
                  </td>
                  <td className="px-3 py-3.5">
                    {r.data.new_year_tp} / {r.data.new_year_total} (
                    {pct(r.data.new_year_recall)})
                  </td>
                  <td className="px-3 py-3.5 text-[#8E2A35]">{r.data.fp}</td>
                  <td className="px-3 py-3.5 font-bold text-[#171615]">
                    {pct(r.data.recall_tpr)}
                  </td>
                  <td className="px-3 py-3.5">{pct(r.data.precision)}</td>
                  <td className="px-3 py-3.5">{r.data.f1_score.toFixed(4)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      {/* Matched & Missed 2019 Leaks */}
      <div className="grid grid-cols-1 gap-5 xl:grid-cols-[minmax(0,2fr)_minmax(0,1fr)]">
        <section className="overflow-hidden rounded-[24px] border border-[#E6E0D6] bg-[#FCFBF8] shadow-[0_2px_12px_rgba(23,22,21,0.04)]">
          <div className="flex items-center justify-between border-b border-[#EFECE4] px-5 py-3.5">
            <div className="flex items-center gap-2.5">
              <span className="flex h-8 w-8 items-center justify-center rounded-full bg-[#171615] text-[#FCFBF8]">
                <CheckCircle2 className="h-4 w-4"/>
              </span>
              <h3 className="text-sm font-bold text-[#171615]">
                Matched Leaks ({matched.length} / 23)
              </h3>
            </div>
            <span className="font-mono text-[11px] text-[#6F6A63]">
              Select Route to inspect on map
            </span>
          </div>

          <div data-lenis-prevent className="no-scrollbar max-h-[420px] overflow-auto">
            <table className="w-full text-left font-mono text-xs">
              <thead className="sticky top-0 border-b border-[#EFECE4] bg-[#F7F4EE] text-[11px] text-[#6F6A63]">
                <tr>
                  <th className="px-4 py-2.5">True Pipe</th>
                  <th className="px-3 py-2.5">Type</th>
                  <th className="px-3 py-2.5">Flagged</th>
                  <th className="px-3 py-2.5">Dist</th>
                  <th className="px-3 py-2.5">Delay</th>
                  <th className="px-4 py-2.5">Dispatch</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[#EFECE4]">
                {matched.map((m) => (
                  <tr key={m.true_link_id} className="hover:bg-[#F7F4EE]/60">
                    <td className="px-4 py-2.5 font-bold text-[#171615]">
                      {m.true_link_id}
                    </td>
                    <td className="px-3 py-2.5">
                      <span
                        className={`rounded-full px-2 py-0.5 text-[10px] font-semibold text-[#171615] ${
                          m.leak_type === "abrupt"
                            ? "bg-[#EEA7B8]"
                            : "bg-[#EED2A5]"
                        }`}
                      >
                        {m.leak_type}
                        {!m.started_in_eval_year ? " · 2018" : ""}
                      </span>
                    </td>
                    <td className="px-3 py-2.5 font-semibold text-[#234E82]">
                      {m.flagged_link_id}
                    </td>
                    <td className="px-3 py-2.5">{m.distance_m.toFixed(1)} m</td>
                    <td className="px-3 py-2.5">
                      {m.delay_in_eval_year_hours.toFixed(1)} h
                    </td>
                    <td className="px-4 py-2.5">
                      <button
                        type="button"
                        onClick={() => onInspectLinkOnMap(m.flagged_link_id)}
                        className="inline-flex items-center gap-1 rounded-full bg-[#171615] px-2.5 py-1 font-sans text-[11px] font-semibold text-[#FCFBF8] transition hover:bg-[#2F2D2B]"
                      >
                        <Compass className="h-3 w-3"/>
                        Route
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>

        <section className="space-y-5">
          {/* Missed Leaks */}
          <div className="rounded-[24px] border border-[#E6E0D6] bg-[#FCFBF8] p-5 shadow-[0_2px_12px_rgba(23,22,21,0.04)]">
            <div className="mb-3.5 flex items-center gap-2.5">
              <span className="flex h-8 w-8 items-center justify-center rounded-full bg-[#171615] text-[#FCFBF8]">
                <XCircle className="h-4 w-4"/>
              </span>
              <h3 className="text-sm font-bold text-[#171615]">
                Missed Leaks ({missed.length} / 23)
              </h3>
            </div>
            <div className="space-y-2.5">
              {missed.map((ms) => (
                <div
                  key={ms.true_link_id}
                  className="rounded-2xl border border-[#ECE7DE] bg-[#F7F4EE]/70 p-3 font-mono text-xs"
                >
                  <div className="flex items-center justify-between">
                    <span className="font-bold text-[#8E2A35]">
                      {ms.true_link_id}
                    </span>
                    <span className="rounded-full bg-[#E8B8A2]/70 px-2 py-0.5 text-[10px] font-semibold text-[#171615]">
                      {ms.leak_type}
                    </span>
                  </div>
                  <div className="mt-1 text-[11px] text-[#6F6A63]">
                    Start: {ms.leak_start_time}
                  </div>
                </div>
              ))}
            </div>
          </div>

          {/* 2018 Calibration Selection */}
          <div className="rounded-[24px] border border-[#E6E0D6] bg-[#FCFBF8] p-5 shadow-[0_2px_12px_rgba(23,22,21,0.04)]">
            <h3 className="text-sm font-bold text-[#171615]">
              2018 Threshold Selection
            </h3>
            <p className="mt-1 text-xs text-[#6F6A63]">
              Operating thresholds locked strictly on 2018 historical leaks before 2019 scoring:
            </p>
            <dl className="mt-3 divide-y divide-[#EFECE4] font-mono text-xs">
              <div className="flex items-center justify-between py-2">
                <dt className="text-[#6F6A63]">Edge-Residual α</dt>
                <dd className="font-bold text-[#171615]">
                  {report.validation_2018_selection.adaptive_edge_residual.selected_alpha.toFixed(
                    1
                  )}{" "}
                  (14/14)
                </dd>
              </div>
              <div className="flex items-center justify-between py-2">
                <dt className="text-[#6F6A63]">Hotelling T² α</dt>
                <dd className="font-bold text-[#171615]">
                  {report.validation_2018_selection.adaptive_hotelling_t2.selected_alpha.toFixed(
                    1
                  )}{" "}
                  (F1{" "}
                  {report.validation_2018_selection.adaptive_hotelling_t2.best_2018_metrics.f1_score.toFixed(
                    4
                  )}
                  )
                </dd>
              </div>
            </dl>
          </div>
        </section>
      </div>
    </div>
  );
}
