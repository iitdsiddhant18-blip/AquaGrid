"use client";

import { useCallback, useEffect, useState } from "react";
import { RefreshCw, ShieldAlert, ShieldCheck, Zap } from "lucide-react";
import {
  fetchAuditLogs,
  fetchAuditSummary,
  fetchTamperScenarios,
  triggerTamperDemo,
} from "@/lib/api";
import type {
  SecurityAuditLog,
  SecurityAuditSummary,
  TamperDemoResponse,
  TamperScenarioInfo,
} from "@/lib/types";

interface SecurityPanelProps {
  sensorIds: string[];
}

export default function SecurityPanel({ sensorIds }: SecurityPanelProps) {
  const [scenarios, setScenarios] = useState<TamperScenarioInfo[]>([]);
  const [summary, setSummary] = useState<SecurityAuditSummary | null>(null);
  const [logs, setLogs] = useState<SecurityAuditLog[]>([]);
  const [statusFilter, setStatusFilter] = useState<string>("ALL");
  const [targetSensor, setTargetSensor] = useState<string>("n1");
  const [runningId, setRunningId] = useState<string | null>(null);
  const [lastResult, setLastResult] = useState<TamperDemoResponse | null>(null);
  const [error, setError] = useState<string | null>(null);

  const refreshAudit = useCallback(async () => {
    setError(null);
    try {
      const [sum, logResp] = await Promise.all([
        fetchAuditSummary(),
        fetchAuditLogs(60, statusFilter),
      ]);
      setSummary(sum);
      setLogs(logResp.logs);
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "Failed to load security audit logs."
      );
    }
  }, [statusFilter]);

  useEffect(() => {
    void fetchTamperScenarios()
      .then(setScenarios)
      .catch((err) =>
        setError(
          err instanceof Error ? err.message : "Failed to load tamper scenarios."
        )
      );
  }, []);

  useEffect(() => {
    void refreshAudit();
  }, [refreshAudit]);

  const handleTrigger = async (scenarioId: string) => {
    setRunningId(scenarioId);
    setError(null);
    try {
      const res = await triggerTamperDemo(scenarioId, targetSensor);
      setLastResult(res);
      await refreshAudit();
    } catch (err) {
      setError(
        err instanceof Error ? err.message : `Tamper check '${scenarioId}' failed.`
      );
    } finally {
      setRunningId(null);
    }
  };

  const handleRunAll = async () => {
    setRunningId("__ALL__");
    setError(null);
    try {
      let finalRes: TamperDemoResponse | null = null;
      for (const sc of scenarios) {
        finalRes = await triggerTamperDemo(sc.id, targetSensor);
      }
      if (finalRes) setLastResult(finalRes);
      await refreshAudit();
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "Failed running all tamper checks."
      );
    } finally {
      setRunningId(null);
    }
  };

  const accepted = summary?.status_counts.ACCEPTED ?? 0;
  const rejected = summary?.status_counts.REJECTED ?? 0;
  const flagged = summary?.status_counts.FLAGGED_SPOOF ?? 0;

  const kpiTiles = [
    {
      label: "Evaluated Packets",
      value: summary?.total ?? "—",
      sub: "Total audited telemetry",
      bg: "bg-[#EED2A5]",
    },
    {
      label: "Accepted",
      value: accepted,
      sub: "Verified HMAC & bounds",
      bg: "bg-[#A6C5ED]",
    },
    {
      label: "Rejected",
      value: rejected,
      sub: "Auth, replay, or range violation",
      bg: "bg-[#EEA7B8]",
    },
    {
      label: "Flagged Spoof",
      value: flagged,
      sub: "Spike or flat-line anomaly",
      bg: "bg-[#E8A4E0]",
    },
  ];

  return (
    <div className="space-y-5">
      {error && (
        <div className="rounded-2xl border border-[#F0D5D8] bg-[#FCEEEF] px-4 py-3 font-mono text-xs text-[#8E2A35]">
          {error}
        </div>
      )}

      {/* Pastel Security Summary Strip */}
      <section className="rounded-[24px] border border-[#E6E0D6] bg-[#FCFBF8] p-5 shadow-[0_2px_12px_rgba(23,22,21,0.04)]">
        <div className="grid grid-cols-1 gap-3.5 sm:grid-cols-2 lg:grid-cols-4">
          {kpiTiles.map((tile) => (
            <div key={tile.label} className={`rounded-[20px] p-4 ${tile.bg}`}>
              <div className="text-xs font-semibold text-[#171615]">{tile.label}</div>
              <div className="mt-3 font-mono text-2xl font-bold text-[#171615]">
                {tile.value}
              </div>
              <div className="mt-1 font-mono text-[11px] text-[#171615]/75">
                {tile.sub}
              </div>
            </div>
          ))}
        </div>
      </section>

      {/* Live Tamper Simulator */}
      <section className="rounded-[24px] border border-[#E6E0D6] bg-[#FCFBF8] p-5 shadow-[0_2px_12px_rgba(23,22,21,0.04)]">
        <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-2.5">
            <span className="flex h-8 w-8 items-center justify-center rounded-full bg-[#171615] text-[#FCFBF8]">
              <ShieldAlert className="h-4 w-4"/>
            </span>
            <div>
              <h2 className="text-sm font-bold text-[#171615]">
                Telemetry Tamper Simulator
              </h2>
              <p className="text-xs text-[#6F6A63]">
                Dispatches forged, replayed, out-of-range, and spoofed frames to verify blocking.
              </p>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <label className="inline-flex items-center gap-2 font-mono text-xs text-[#6F6A63]">
              Target:
              <select
                value={targetSensor}
                onChange={(e) => setTargetSensor(e.target.value)}
                className="rounded-full border border-[#E6E0D6] bg-[#F7F4EE] px-3 py-1 font-mono text-xs font-semibold text-[#171615]"
              >
                {(sensorIds.length > 0 ? sensorIds : ["n1"]).map((sid) => (
                  <option key={sid} value={sid}>
                    {sid}
                  </option>
                ))}
              </select>
            </label>

            <button
              type="button"
              disabled={runningId !== null || scenarios.length === 0}
              onClick={() => void handleRunAll()}
              className="inline-flex items-center gap-1.5 rounded-full bg-[#171615] px-4 py-1.5 text-xs font-semibold text-[#FCFBF8] transition hover:bg-[#2F2D2B] disabled:opacity-60"
            >
              <Zap className="h-3.5 w-3.5"/>
              {runningId === "__ALL__" ? "Running Suite..." : "Run All 7 Checks"}
            </button>
          </div>
        </div>

        <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-2 lg:grid-cols-4">
          {scenarios.map((sc) => (
            <button
              key={sc.id}
              type="button"
              disabled={runningId !== null}
              onClick={() => void handleTrigger(sc.id)}
              className="rounded-2xl border border-[#ECE7DE] bg-[#F7F4EE]/80 p-3.5 text-left transition hover:-translate-y-0.5 hover:border-[#171615]/30 hover:bg-[#F2EEE6] disabled:opacity-60"
            >
              <div className="flex items-center justify-between gap-2 font-mono text-xs">
                <span className="font-bold text-[#171615]">{sc.id}</span>
                <span
                  className={`rounded-full px-2 py-0.5 text-[10px] font-semibold text-[#171615] ${
                    sc.expected_status === "FLAGGED_SPOOF"
                      ? "bg-[#E8A4E0]"
                      : "bg-[#EEA7B8]"
                  }`}
                >
                  {sc.expected_status}
                </span>
              </div>
              <div className="mt-1.5 text-[11px] text-[#6F6A63]">
                STRIDE: {sc.stride}
              </div>
            </button>
          ))}
        </div>

        {lastResult && (
          <div className="mt-4 rounded-2xl border border-[#D7E4D8] bg-[#EEF6EF] p-3.5 font-mono text-xs">
            <div className="flex flex-wrap items-center justify-between gap-2 text-[#245A36]">
              <span className="inline-flex items-center gap-1.5 font-bold">
                <ShieldCheck className="h-4 w-4"/>
                Blocked {lastResult.scenario} on {lastResult.target_sensor_id} →{" "}
                {lastResult.verdict.status}
              </span>
              <span>
                Audit #{lastResult.audit_id} · forwarded={String(lastResult.queued)}
              </span>
            </div>
            {lastResult.verdict.violations.map((v, i) => (
              <div key={i} className="mt-1 text-[11px] text-[#245A36]/85">
                [{v.code}] {v.message}
              </div>
            ))}
          </div>
        )}
      </section>

      {/* Audit Log Table */}
      <section className="overflow-hidden rounded-[24px] border border-[#E6E0D6] bg-[#FCFBF8] shadow-[0_2px_12px_rgba(23,22,21,0.04)]">
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#EFECE4] px-5 py-3.5">
          <h3 className="text-sm font-bold text-[#171615]">
            Security Audit Log ({logs.length} recent)
          </h3>

          <div className="flex flex-wrap items-center gap-1.5">
            {["ALL", "REJECTED", "FLAGGED_SPOOF", "ACCEPTED"].map((st) => (
              <button
                key={st}
                type="button"
                onClick={() => setStatusFilter(st)}
                className={`rounded-full px-3 py-1 font-mono text-[11px] font-semibold transition ${
                  statusFilter === st
                    ? "bg-[#171615] text-[#FCFBF8]"
                    : "bg-[#F2EEE6] text-[#6F6A63] hover:text-[#171615]"
                }`}
              >
                {st}
              </button>
            ))}
            <button
              type="button"
              onClick={() => void refreshAudit()}
              aria-label="Refresh audit logs"
              className="inline-flex h-8 w-8 items-center justify-center rounded-full border border-[#E6E0D6] bg-[#FCFBF8] text-[#171615] transition hover:bg-[#F2EEE6]"
            >
              <RefreshCw className="h-3.5 w-3.5"/>
            </button>
          </div>
        </div>

        <div data-lenis-prevent className="no-scrollbar max-h-[400px] overflow-auto">
          <table className="w-full text-left font-mono text-xs">
            <thead className="sticky top-0 border-b border-[#EFECE4] bg-[#F7F4EE] text-[11px] text-[#6F6A63]">
              <tr>
                <th className="px-4 py-2.5">ID</th>
                <th className="px-3 py-2.5">Status</th>
                <th className="px-3 py-2.5">Gateway</th>
                <th className="px-3 py-2.5">Violations</th>
                <th className="px-3 py-2.5">Nonce</th>
                <th className="px-4 py-2.5">Evaluated (UTC)</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-[#EFECE4]">
              {logs.map((row) => (
                <tr key={row.id} className="hover:bg-[#F7F4EE]/60">
                  <td className="px-4 py-2.5 text-[#6F6A63]">#{row.id}</td>
                  <td className="px-3 py-2.5">
                    <span
                      className={`rounded-full px-2.5 py-0.5 text-[10px] font-semibold text-[#171615] ${
                        row.status === "ACCEPTED"
                          ? "bg-[#A6C5ED]"
                          : row.status === "FLAGGED_SPOOF"
                          ? "bg-[#E8A4E0]"
                          : "bg-[#EEA7B8]"
                      }`}
                    >
                      {row.status}
                    </span>
                  </td>
                  <td className="px-3 py-2.5 text-[#171615]">{row.gateway_id}</td>
                  <td className="px-3 py-2.5 text-[#8E2A35]">
                    {row.violation_codes.length > 0
                      ? row.violation_codes.join(", ")
                      : "—"}
                  </td>
                  <td className="px-3 py-2.5 text-[#6F6A63]">{row.nonce}</td>
                  <td className="px-4 py-2.5 text-[#6F6A63]">
                    {row.evaluated_at_utc.replace("T", " ").slice(0, 19)}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
    </div>
  );
}
