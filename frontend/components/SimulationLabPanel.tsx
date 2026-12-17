"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import {
  Compass,
  Droplets,
  FlaskConical,
  Play,
  Radio,
  RotateCcw,
  ShieldOff,
} from "lucide-react";
import {
  fetchBurstCatalog,
  fetchObservability,
  runWhatIfSimulation,
  updateSensorQuarantine,
} from "@/lib/api";
import type {
  BurstScenario,
  NetworkTopology,
  ObservabilityReport,
  WhatIfSummary,
} from "@/lib/types";

interface SimulationLabPanelProps {
  topology: NetworkTopology | null;
  sensorIds: string[];
  replaying: boolean;
  onInspectLinkOnMap: (linkId: string) => void;
  onReplayScenario: (scenarioLinkId: string) => void;
}

const MIN_ACTIVE_SENSORS = 25;

function formatInr(amount: number): string {
  return `₹${amount.toLocaleString("en-IN", {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  })}`;
}

export default function SimulationLabPanel({
  topology,
  sensorIds,
  replaying,
  onInspectLinkOnMap,
  onReplayScenario,
}: SimulationLabPanelProps) {
  // 1. Sensor Outage Resilience state
  const [observability, setObservability] = useState<ObservabilityReport | null>(null);
  const [updatingSensor, setUpdatingSensor] = useState<string | null>(null);
  const [resilienceError, setResilienceError] = useState<string | null>(null);

  // 2. Hydraulic What-If Simulator state
  const [linkId, setLinkId] = useState<string>("p497");
  const [diameterMm, setDiameterMm] = useState<number>(25);
  const [durationHours, setDurationHours] = useState<number>(2);
  const [onsetHour, setOnsetHour] = useState<number>(1);
  const [tariffInr, setTariffInr] = useState<number>(25);
  const [streamToPipeline, setStreamToPipeline] = useState<boolean>(false);
  const [simulating, setSimulating] = useState<boolean>(false);
  const [whatIfResult, setWhatIfResult] = useState<WhatIfSummary | null>(null);
  const [whatIfError, setWhatIfError] = useState<string | null>(null);

  // 3. Verified 2019 20-Burst Catalog state
  const [catalog, setCatalog] = useState<BurstScenario[]>([]);
  const [typeFilter, setTypeFilter] = useState<"ALL" | "abrupt" | "incipient">("ALL");
  const [catalogError, setCatalogError] = useState<string | null>(null);

  const pipeIds = useMemo(() => {
    if (!topology) return [];
    return topology.edges
      .filter((e) => e.link_type === "pipe")
      .map((e) => e.link_id)
      .sort();
  }, [topology]);

  const sortedSensors = useMemo(() => {
    if (sensorIds.length > 0) return [...sensorIds].sort();
    if (!observability) return [];
    return [...observability.active_sensors, ...observability.dropped_sensors].sort();
  }, [sensorIds, observability]);

  const loadLabData = useCallback(async () => {
    setResilienceError(null);
    setCatalogError(null);
    const [obsRes, catRes] = await Promise.allSettled([
      fetchObservability(),
      fetchBurstCatalog(),
    ]);
    if (obsRes.status === "fulfilled") {
      setObservability(obsRes.value);
    } else {
      setResilienceError(
        obsRes.reason instanceof Error
          ? obsRes.reason.message
          : "Failed to load sensor observability status."
      );
    }
    if (catRes.status === "fulfilled") {
      setCatalog(catRes.value.scenarios);
    } else {
      setCatalogError(
        catRes.reason instanceof Error
          ? catRes.reason.message
          : "Failed to load 2019 burst catalog."
      );
    }
  }, []);

  useEffect(() => {
    void loadLabData();
  }, [loadLabData]);

  const droppedSet = useMemo(
    () => new Set(observability?.dropped_sensors ?? []),
    [observability]
  );

  const handleToggleSensor = async (sid: string) => {
    setResilienceError(null);
    const isDropped = droppedSet.has(sid);
    if (!isDropped && observability && observability.active_sensor_count <= MIN_ACTIVE_SENSORS) {
      setResilienceError(
        `Safety floor reached: at least ${MIN_ACTIVE_SENSORS} active sensors are required for reliable localization.`
      );
      return;
    }

    setUpdatingSensor(sid);
    try {
      const updated = await updateSensorQuarantine(
        isDropped ? { restore: [sid] } : { quarantine: [sid] }
      );
      setObservability(updated);
    } catch (err) {
      setResilienceError(
        err instanceof Error ? err.message : `Failed to update quarantine for ${sid}.`
      );
    } finally {
      setUpdatingSensor(null);
    }
  };

  const handleRestoreAll = async () => {
    setResilienceError(null);
    setUpdatingSensor("__ALL__");
    try {
      const updated = await updateSensorQuarantine({ restore_all: true });
      setObservability(updated);
    } catch (err) {
      setResilienceError(
        err instanceof Error ? err.message : "Failed to restore quarantined sensors."
      );
    } finally {
      setUpdatingSensor(null);
    }
  };

  const handleRunWhatIf = async (e: React.FormEvent) => {
    e.preventDefault();
    setWhatIfError(null);
    const cleanLink = linkId.trim();
    if (!cleanLink) {
      setWhatIfError("Enter a valid pipe ID (e.g. p497).");
      return;
    }
    const clampedOnset = Math.min(Math.max(0, onsetHour), Math.max(0, durationHours - 0.25));
    setSimulating(true);
    try {
      const res = await runWhatIfSimulation({
        link_id: cleanLink,
        leak_diameter_mm: diameterMm,
        duration_hours: durationHours,
        leak_onset_hour: clampedOnset,
        tariff_inr_per_m3: tariffInr,
        stream_to_pipeline: streamToPipeline,
      });
      setWhatIfResult(res);
    } catch (err) {
      setWhatIfError(
        err instanceof Error ? err.message : "Hydraulic simulation failed."
      );
    } finally {
      setSimulating(false);
    }
  };

  const filteredCatalog = useMemo(() => {
    if (typeFilter === "ALL") return catalog;
    return catalog.filter((row) => row.leak_type === typeFilter);
  }, [catalog, typeFilter]);

  return (
    <div className="space-y-5">
      {/* Section 1: Sensor Outage Resilience (Dynamic Harmonic Laplacian) */}
      <section className="rounded-[24px] border border-[#E6E0D6] bg-[#FCFBF8] p-5 shadow-[0_2px_12px_rgba(23,22,21,0.04)]">
        <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-2.5">
            <span className="flex h-8 w-8 items-center justify-center rounded-full bg-[#171615] text-[#FCFBF8]">
              <Radio className="h-4 w-4"/>
            </span>
            <div>
              <h1 className="text-sm font-bold text-[#171615]">
                Sensor Outage Resilience (Dynamic Laplacian)
              </h1>
              <p className="text-xs text-[#6F6A63]">
                Toggle sensors into quarantine to test graceful harmonic degradation (minimum {MIN_ACTIVE_SENSORS} active sensors).
              </p>
            </div>
          </div>

          <button
            type="button"
            disabled={
              updatingSensor !== null || (observability?.dropped_sensor_count ?? 0) === 0
            }
            onClick={() => void handleRestoreAll()}
            className="inline-flex items-center gap-1.5 rounded-full bg-[#171615] px-4 py-1.5 text-xs font-semibold text-[#FCFBF8] transition hover:opacity-90 disabled:cursor-not-allowed disabled:opacity-50"
          >
            <RotateCcw className="h-3.5 w-3.5"/>
            Restore All Sensors
          </button>
        </div>

        {resilienceError && (
          <div className="mb-4 rounded-2xl border border-[#F0D5D8] bg-[#FCEEEF] px-4 py-2.5 font-mono text-xs text-[#8E2A35]">
            {resilienceError}
          </div>
        )}

        {/* 3 Pastel Observability KPI Tiles */}
        <div className="grid grid-cols-1 gap-3.5 sm:grid-cols-3">
          <div className="rounded-[20px] bg-[#A6C5ED] p-4">
            <div className="text-xs font-semibold text-[#171615]">Active Sensors</div>
            <div className="mt-2 font-mono text-2xl font-bold tabular-nums text-[#171615]">
              {observability
                ? `${observability.active_sensor_count} / ${observability.total_sensors}`
                : "—"}
            </div>
            <div className="mt-1 font-mono text-[11px] text-[#171615]/75">
              {observability?.degraded_mode
                ? `${observability.dropped_sensor_count} quarantined (degraded mode)`
                : "Full sensor coverage"}
            </div>
          </div>

          <div className="rounded-[20px] bg-[#C7A6EE] p-4">
            <div className="text-xs font-semibold text-[#171615]">Network Observability</div>
            <div className="mt-2 font-mono text-2xl font-bold tabular-nums text-[#171615]">
              {observability ? `${(observability.observability_ratio * 100).toFixed(2)}%` : "—"}
            </div>
            <div className="mt-1 font-mono text-[11px] text-[#171615]/75">
              {observability
                ? `${observability.observable_edge_count} of ${observability.baseline_observable_edge_count} edges`
                : "Loading operator"}
            </div>
          </div>

          <div
            className={`rounded-[20px] p-4 ${
              (observability?.newly_blind_edge_count ?? 0) > 0
                ? "bg-[#EEA7B8]"
                : "bg-[#EED2A5]"
            }`}
          >
            <div className="text-xs font-semibold text-[#171615]">Newly Blind Pipes</div>
            <div className="mt-2 font-mono text-2xl font-bold tabular-nums text-[#171615]">
              {observability ? observability.newly_blind_edge_count : "—"}
            </div>
            <div className="mt-1 font-mono text-[11px] text-[#171615]/75">
              Masked automatically to prevent false alarms
            </div>
          </div>
        </div>

        {/* 33-Sensor Interactive Quarantine Grid */}
        <div className="mt-4">
          <div className="mb-2 flex items-center justify-between font-mono text-[11px] text-[#6F6A63]">
            <span>Click any sensor node to quarantine or restore</span>
            <span>
              Quarantined: {observability?.dropped_sensors.join(", ") || "None"}
            </span>
          </div>
          <div className="flex flex-wrap gap-1.5">
            {sortedSensors.map((sid) => {
              const isDropped = droppedSet.has(sid);
              const busy = updatingSensor === sid || updatingSensor === "__ALL__";
              return (
                <button
                  key={sid}
                  type="button"
                  disabled={busy}
                  onClick={() => void handleToggleSensor(sid)}
                  className={`inline-flex items-center gap-1 rounded-full border px-3 py-1 font-mono text-xs transition disabled:opacity-50 ${
                    isDropped
                      ? "border-[#EEA7B8] bg-[#EEA7B8] font-bold text-[#171615]"
                      : "border-[#ECE7DE] bg-[#F7F4EE] text-[#171615] hover:border-[#171615]/30 hover:bg-[#F2EEE6]"
                  }`}
                >
                  {isDropped && <ShieldOff className="h-3 w-3"/>}
                  {sid}
                </button>
              );
            })}
          </div>
        </div>

        {observability && observability.newly_blind_link_ids.length > 0 && (
          <div className="mt-4 rounded-2xl border border-[#ECE7DE] bg-[#F7F4EE]/80 p-3 font-mono text-[11px]">
            <span className="font-semibold text-[#171615]">Masked blind links: </span>
            <span className="text-[#6F6A63]">
              {observability.newly_blind_link_ids.join(", ")}
            </span>
          </div>
        )}
      </section>

      {/* Section 2: Two-Column Grid — Hydraulic What-If Simulator + 2019 20-Burst Catalog */}
      <div className="grid grid-cols-1 gap-5 xl:grid-cols-[minmax(0,1fr)_minmax(0,1.15fr)]">
        {/* Left: Live Hydraulic What-If Leak Simulator */}
        <section className="rounded-[24px] border border-[#E6E0D6] bg-[#FCFBF8] p-5 shadow-[0_2px_12px_rgba(23,22,21,0.04)]">
          <div className="mb-4 flex items-center gap-2.5">
            <span className="flex h-8 w-8 items-center justify-center rounded-full bg-[#171615] text-[#FCFBF8]">
              <FlaskConical className="h-4 w-4"/>
            </span>
            <div>
              <h2 className="text-sm font-bold text-[#171615]">
                Hydraulic What-If Leak Simulator
              </h2>
              <p className="text-xs text-[#6F6A63]">
                Inject a pressure-driven burst on any nominal pipe and inspect sensor pressure drops.
              </p>
            </div>
          </div>

          <form onSubmit={(e) => void handleRunWhatIf(e)} className="space-y-3.5">
            <div className="grid grid-cols-2 gap-3 sm:grid-cols-3">
              <label className="block text-xs">
                <span className="mb-1 block font-medium text-[#6F6A63]">Pipe ID</span>
                <input
                  type="text"
                  list="ltown-pipe-ids"
                  value={linkId}
                  onChange={(e) => setLinkId(e.target.value)}
                  placeholder="p497"
                  className="w-full rounded-xl border border-[#E6E0D6] bg-[#F7F4EE] px-3 py-2 font-mono text-xs font-semibold text-[#171615]"
                />
                <datalist id="ltown-pipe-ids">
                  {pipeIds.map((pid) => (
                    <option key={pid} value={pid} />
                  ))}
                </datalist>
              </label>

              <label className="block text-xs">
                <span className="mb-1 block font-medium text-[#6F6A63]">Diameter (mm)</span>
                <input
                  type="number"
                  min={5}
                  max={250}
                  step={5}
                  value={diameterMm}
                  onChange={(e) => setDiameterMm(Number(e.target.value))}
                  className="w-full rounded-xl border border-[#E6E0D6] bg-[#F7F4EE] px-3 py-2 font-mono text-xs font-semibold text-[#171615]"
                />
              </label>

              <label className="block text-xs">
                <span className="mb-1 block font-medium text-[#6F6A63]">Duration (h)</span>
                <input
                  type="number"
                  min={1}
                  max={12}
                  step={1}
                  value={durationHours}
                  onChange={(e) => {
                    const nextDur = Math.max(1, Math.min(12, Math.round(Number(e.target.value))));
                    setDurationHours(nextDur);
                    if (onsetHour >= nextDur) setOnsetHour(Math.max(0, nextDur - 1));
                  }}
                  className="w-full rounded-xl border border-[#E6E0D6] bg-[#F7F4EE] px-3 py-2 font-mono text-xs font-semibold text-[#171615]"
                />
              </label>

              <label className="block text-xs">
                <span className="mb-1 block font-medium text-[#6F6A63]">Onset Hour</span>
                <input
                  type="number"
                  min={0}
                  max={Math.max(0, durationHours - 0.5)}
                  step={0.5}
                  value={onsetHour}
                  onChange={(e) => setOnsetHour(Number(e.target.value))}
                  className="w-full rounded-xl border border-[#E6E0D6] bg-[#F7F4EE] px-3 py-2 font-mono text-xs font-semibold text-[#171615]"
                />
              </label>

              <label className="block text-xs">
                <span className="mb-1 block font-medium text-[#6F6A63]">Tariff (₹/m³)</span>
                <input
                  type="number"
                  min={1}
                  max={500}
                  step={1}
                  value={tariffInr}
                  onChange={(e) => setTariffInr(Number(e.target.value))}
                  className="w-full rounded-xl border border-[#E6E0D6] bg-[#F7F4EE] px-3 py-2 font-mono text-xs font-semibold text-[#171615]"
                />
              </label>

              <label className="flex items-end pb-2 text-xs">
                <span className="inline-flex cursor-pointer items-center gap-2 font-medium text-[#171615]">
                  <input
                    type="checkbox"
                    checked={streamToPipeline}
                    onChange={(e) => setStreamToPipeline(e.target.checked)}
                    className="h-4 w-4 rounded border-[#E6E0D6]"
                  />
                  Stream live
                </span>
              </label>
            </div>

            <div className="flex flex-wrap items-center gap-2">
              <button
                type="submit"
                disabled={simulating}
                className="inline-flex items-center gap-1.5 rounded-full bg-[#171615] px-5 py-2 text-xs font-semibold text-[#FCFBF8] transition hover:opacity-90 disabled:opacity-60"
              >
                <Droplets className="h-3.5 w-3.5"/>
                {simulating ? "Solving Pressure Transient..." : "Run What-If Simulation"}
              </button>

              {whatIfResult && (
                <button
                  type="button"
                  onClick={() => onInspectLinkOnMap(whatIfResult.link_id)}
                  className="inline-flex items-center gap-1.5 rounded-full border border-[#E6E0D6] bg-[#F7F4EE] px-4 py-2 text-xs font-semibold text-[#171615] transition hover:bg-[#F2EEE6]"
                >
                  <Compass className="h-3.5 w-3.5"/>
                  Inspect {whatIfResult.link_id} on Map
                </button>
              )}
            </div>
          </form>

          {whatIfError && (
            <div className="mt-4 rounded-2xl border border-[#F0D5D8] bg-[#FCEEEF] px-4 py-2.5 font-mono text-xs text-[#8E2A35]">
              {whatIfError}
            </div>
          )}

          {whatIfResult && (
            <div className="mt-5 space-y-4 border-t border-[#EFECE4] pt-4">
              <div className="grid grid-cols-3 gap-2.5">
                <div className="rounded-2xl bg-[#EED2A5] p-3">
                  <div className="text-[11px] font-semibold text-[#171615]">Peak Rate</div>
                  <div className="mt-1 font-mono text-base font-bold tabular-nums text-[#171615]">
                    {whatIfResult.peak_leak_rate_l_per_min.toFixed(1)} L/min
                  </div>
                </div>
                <div className="rounded-2xl bg-[#A6C5ED] p-3">
                  <div className="text-[11px] font-semibold text-[#171615]">Volume Lost</div>
                  <div className="mt-1 font-mono text-base font-bold tabular-nums text-[#171615]">
                    {whatIfResult.total_leak_volume_m3.toFixed(2)} m³
                  </div>
                </div>
                <div className="rounded-2xl bg-[#EEA7B8] p-3">
                  <div className="text-[11px] font-semibold text-[#171615]">Est. Cost</div>
                  <div className="mt-1 font-mono text-base font-bold tabular-nums text-[#171615]">
                    {formatInr(whatIfResult.estimated_cost_inr)}
                  </div>
                </div>
              </div>

              <div>
                <div className="mb-2 flex items-center justify-between font-mono text-[11px] text-[#6F6A63]">
                  <span>Top-5 Affected Pressure Sensors ({whatIfResult.frame_count} ticks)</span>
                  {whatIfResult.streamed_to_pipeline && (
                    <span className="text-[#245A36]">
                      Streamed {whatIfResult.frames_streamed} signed frames
                    </span>
                  )}
                </div>
                <div className="space-y-1.5">
                  {whatIfResult.top_affected_sensors.map((s) => (
                    <div
                      key={s.sensor_id}
                      className="flex items-center justify-between rounded-xl border border-[#ECE7DE] bg-[#F7F4EE]/80 px-3 py-2 font-mono text-xs"
                    >
                      <span className="font-bold text-[#171615]">{s.sensor_id}</span>
                      <span className="text-[#8E2A35]">
                        −{s.peak_pressure_drop_m.toFixed(3)} m drop
                      </span>
                      <span className="text-[#6F6A63]">
                        min {s.min_pressure_m.toFixed(2)} m
                      </span>
                    </div>
                  ))}
                </div>
              </div>
            </div>
          )}
        </section>

        {/* Right: 2019 Verified 20-Burst Replay Catalog */}
        <section className="flex flex-col overflow-hidden rounded-[24px] border border-[#E6E0D6] bg-[#FCFBF8] shadow-[0_2px_12px_rgba(23,22,21,0.04)]">
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#EFECE4] px-5 py-4">
            <div>
              <h2 className="text-sm font-bold text-[#171615]">
                2019 Verified Burst Catalog ({filteredCatalog.length})
              </h2>
              <p className="text-xs text-[#6F6A63]">
                Replay any matched 2019 burst window live through the signed ingestion stream.
              </p>
            </div>

            <div className="flex items-center gap-1">
              {(["ALL", "abrupt", "incipient"] as const).map((kind) => (
                <button
                  key={kind}
                  type="button"
                  onClick={() => setTypeFilter(kind)}
                  className={`rounded-full px-3 py-1 font-mono text-[11px] font-semibold transition ${
                    typeFilter === kind
                      ? "bg-[#171615] text-[#FCFBF8]"
                      : "bg-[#F2EEE6] text-[#6F6A63] hover:text-[#171615]"
                  }`}
                >
                  {kind}
                </button>
              ))}
            </div>
          </div>

          {catalogError && (
            <div className="m-4 rounded-2xl border border-[#F0D5D8] bg-[#FCEEEF] px-4 py-2.5 font-mono text-xs text-[#8E2A35]">
              {catalogError}
            </div>
          )}

          <div
            data-lenis-prevent
            className="no-scrollbar max-h-[470px] flex-1 overflow-auto"
          >
            <table className="w-full text-left font-mono text-xs">
              <thead className="sticky top-0 border-b border-[#EFECE4] bg-[#F7F4EE] text-[11px] text-[#6F6A63]">
                <tr>
                  <th className="px-4 py-2.5">True Pipe</th>
                  <th className="px-3 py-2.5">Type</th>
                  <th className="px-3 py-2.5">Step</th>
                  <th className="px-3 py-2.5">Delay</th>
                  <th className="px-4 py-2.5 text-right">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[#EFECE4]">
                {filteredCatalog.map((row) => (
                  <tr key={row.true_link_id} className="hover:bg-[#F7F4EE]/60">
                    <td className="px-4 py-2.5">
                      <span className="font-bold text-[#171615]">{row.true_link_id}</span>
                      <span className="ml-1.5 text-[10px] text-[#6F6A63]">
                        → {row.flagged_link_id}
                      </span>
                    </td>
                    <td className="px-3 py-2.5">
                      <span
                        className={`rounded-full px-2 py-0.5 text-[10px] font-semibold text-[#171615] ${
                          row.leak_type === "abrupt" ? "bg-[#EEA7B8]" : "bg-[#EED2A5]"
                        }`}
                      >
                        {row.leak_type}
                      </span>
                    </td>
                    <td className="px-3 py-2.5 tabular-nums text-[#6F6A63]">
                      #{row.start_step}
                    </td>
                    <td className="px-3 py-2.5 tabular-nums text-[#171615]">
                      {row.delay_in_eval_year_hours.toFixed(1)} h
                    </td>
                    <td className="px-4 py-2.5 text-right">
                      <div className="inline-flex items-center gap-1.5">
                        <button
                          type="button"
                          disabled={replaying}
                          onClick={() => onReplayScenario(row.true_link_id)}
                          className="inline-flex items-center gap-1 rounded-full bg-[#171615] px-2.5 py-1 font-sans text-[11px] font-semibold text-[#FCFBF8] transition hover:opacity-90 disabled:opacity-50"
                        >
                          <Play className="h-3 w-3"/>
                          Replay
                        </button>
                        <button
                          type="button"
                          onClick={() => onInspectLinkOnMap(row.flagged_link_id)}
                          aria-label={`Inspect ${row.flagged_link_id} on map`}
                          className="inline-flex h-6 w-6 items-center justify-center rounded-full border border-[#E6E0D6] bg-[#FCFBF8] text-[#171615] transition hover:bg-[#F2EEE6]"
                        >
                          <Compass className="h-3 w-3"/>
                        </button>
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      </div>
    </div>
  );
}