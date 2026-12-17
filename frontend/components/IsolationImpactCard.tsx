"use client";

import { useEffect, useState } from "react";
import { AlertTriangle, Droplets, GitBranch, IndianRupee, Wrench } from "lucide-react";
import { fetchLinkIsolation } from "@/lib/api";
import type { LeakImpactResponse } from "@/lib/types";

interface IsolationImpactCardProps {
  linkId: string | null;
}

function formatInr(amount: number): string {
  return `₹${amount.toLocaleString("en-IN", {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  })}`;
}

export default function IsolationImpactCard({ linkId }: IsolationImpactCardProps) {
  const [diameterMm, setDiameterMm] = useState<number>(25);
  const [elapsedHours, setElapsedHours] = useState<number>(2);
  const [tariffInr, setTariffInr] = useState<number>(25);
  const [impact, setImpact] = useState<LeakImpactResponse | null>(null);
  const [loading, setLoading] = useState<boolean>(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!linkId) {
      setImpact(null);
      setError(null);
      return;
    }

    let cancelled = false;
    const timer = setTimeout(() => {
      setLoading(true);
      setError(null);
      void fetchLinkIsolation(linkId, {
        leak_diameter_mm: diameterMm,
        elapsed_hours: elapsedHours,
        tariff_inr_per_m3: tariffInr,
      })
        .then((res) => {
          if (!cancelled) setImpact(res);
        })
        .catch((err) => {
          if (!cancelled) {
            setError(
              err instanceof Error
                ? err.message
                : `Failed to compute isolation plan for ${linkId}.`
            );
          }
        })
        .finally(() => {
          if (!cancelled) setLoading(false);
        });
    }, 180);

    return () => {
      cancelled = true;
      clearTimeout(timer);
    };
  }, [linkId, diameterMm, elapsedHours, tariffInr]);

  if (!linkId) {
    return (
      <section className="flex flex-wrap items-center justify-between gap-3 rounded-[24px] border border-dashed border-[#DFD8CC] bg-[#FCFBF8] px-5 py-4">
        <div className="flex items-center gap-2.5">
          <span className="flex h-8 w-8 items-center justify-center rounded-full bg-[#171615] text-[#FCFBF8]">
            <Wrench className="h-4 w-4"/>
          </span>
          <div>
            <h2 className="text-sm font-bold text-[#171615]">
              Valve Isolation &amp; Water-Loss Sizing
            </h2>
            <p className="text-xs text-[#6F6A63]">
              Select any pipe or leak alert on the map to compute shutoff junctions, blast radius, and hourly NRW cost.
            </p>
          </div>
        </div>
      </section>
    );
  }

  const iso = impact?.isolation;
  const nrw = impact?.nrw_loss;

  return (
    <section className="rounded-[24px] border border-[#E6E0D6] bg-[#FCFBF8] p-5 shadow-[0_2px_12px_rgba(23,22,21,0.04)]">
      {/* Header + Live Orifice Parameter Controls */}
      <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-2.5">
          <span className="flex h-8 w-8 items-center justify-center rounded-full bg-[#171615] text-[#FCFBF8]">
            <Wrench className="h-4 w-4"/>
          </span>
          <div>
            <div className="flex flex-wrap items-center gap-2">
              <h2 className="text-sm font-bold text-[#171615]">
                Valve Isolation &amp; NRW Impact — Pipe {linkId}
              </h2>
              {iso && (
                <span
                  className={`rounded-full px-2.5 py-0.5 font-mono text-[10px] font-semibold text-[#171615] ${
                    iso.is_hydraulic_bridge ? "bg-[#EEA7B8]" : "bg-[#A6C5ED]"
                  }`}
                >
                  {iso.is_hydraulic_bridge ? "Hydraulic Bridge" : "Redundant Loop"}
                </span>
              )}
              {impact && (
                <span className="rounded-full bg-[#F2EEE6] px-2.5 py-0.5 font-mono text-[10px] font-semibold text-[#6F6A63]">
                  Head: {nrw?.pressure_head_m.toFixed(1)} m ({impact.pressure_source.replace("_", " ")})
                </span>
              )}
            </div>
            <p className="text-xs text-[#6F6A63]">
              Shutoff boundary analysis and Torricelli orifice loss estimate
            </p>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2 font-mono text-[11px]">
          <label className="inline-flex items-center gap-1.5 rounded-full border border-[#E6E0D6] bg-[#F7F4EE] px-3 py-1 text-[#6F6A63]">
            <span>Dia (mm)</span>
            <input
              type="number"
              min={5}
              max={300}
              step={5}
              value={diameterMm}
              onChange={(e) => {
                const v = Number(e.target.value);
                if (Number.isFinite(v) && v > 0) setDiameterMm(v);
              }}
              className="w-12 bg-transparent text-right font-semibold text-[#171615] focus:outline-none"
            />
          </label>

          <label className="inline-flex items-center gap-1.5 rounded-full border border-[#E6E0D6] bg-[#F7F4EE] px-3 py-1 text-[#6F6A63]">
            <span>Hours</span>
            <input
              type="number"
              min={0.5}
              max={48}
              step={0.5}
              value={elapsedHours}
              onChange={(e) => {
                const v = Number(e.target.value);
                if (Number.isFinite(v) && v >= 0) setElapsedHours(v);
              }}
              className="w-11 bg-transparent text-right font-semibold text-[#171615] focus:outline-none"
            />
          </label>

          <label className="inline-flex items-center gap-1.5 rounded-full border border-[#E6E0D6] bg-[#F7F4EE] px-3 py-1 text-[#6F6A63]">
            <span>₹/m³</span>
            <input
              type="number"
              min={1}
              max={500}
              step={1}
              value={tariffInr}
              onChange={(e) => {
                const v = Number(e.target.value);
                if (Number.isFinite(v) && v > 0) setTariffInr(v);
              }}
              className="w-11 bg-transparent text-right font-semibold text-[#171615] focus:outline-none"
            />
          </label>
        </div>
      </div>

      {error && (
        <div className="rounded-2xl border border-[#F0D5D8] bg-[#FCEEEF] px-4 py-2.5 font-mono text-xs text-[#8E2A35]">
          {error}
        </div>
      )}

      {!error && loading && !impact && (
        <div className="rounded-2xl border border-dashed border-[#DFD8CC] bg-[#F7F4EE]/60 p-4 font-mono text-xs text-[#6F6A63]">
          Computing shutoff junctions and Torricelli water-loss estimate for {linkId}...
        </div>
      )}

      {iso && nrw && (
        <>
          {/* 4 Pastel Metric Tiles */}
          <div className="grid grid-cols-1 gap-3.5 sm:grid-cols-2 lg:grid-cols-4">
            <div className="rounded-[20px] bg-[#EED2A5] p-4">
              <div className="flex items-center gap-1.5 text-xs font-semibold text-[#171615]">
                <Wrench className="h-3.5 w-3.5"/>
                Shutoff Junctions
              </div>
              <div className="mt-2.5 font-mono text-lg font-bold text-[#171615]">
                {iso.shutoff_junctions.join(", ") || "—"}
              </div>
              <div className="mt-1 font-mono text-[11px] text-[#171615]/75">
                {iso.closed_adjacent_link_ids.length} adjacent pipes closed
              </div>
            </div>

            <div className="rounded-[20px] bg-[#A6C5ED] p-4">
              <div className="flex items-center gap-1.5 text-xs font-semibold text-[#171615]">
                <GitBranch className="h-3.5 w-3.5"/>
                Blast Radius
              </div>
              <div className="mt-2.5 font-mono text-lg font-bold tabular-nums text-[#171615]">
                {iso.affected_junction_count} nodes ({iso.percent_network_affected.toFixed(2)}%)
              </div>
              <div className="mt-1 font-mono text-[11px] text-[#171615]/75">
                {iso.isolated_pipe_length_m.toFixed(1)} m isolated span
              </div>
            </div>

            <div className="rounded-[20px] bg-[#C7A6EE] p-4">
              <div className="flex items-center gap-1.5 text-xs font-semibold text-[#171615]">
                <Droplets className="h-3.5 w-3.5"/>
                Leak Flow Rate
              </div>
              <div className="mt-2.5 font-mono text-lg font-bold tabular-nums text-[#171615]">
                {nrw.flow_rate_l_per_min.toFixed(1)} L/min
              </div>
              <div className="mt-1 font-mono text-[11px] text-[#171615]/75">
                {nrw.flow_rate_m3_per_hr.toFixed(2)} m³/hr · Cd {nrw.discharge_coeff}
              </div>
            </div>

            <div className="rounded-[20px] bg-[#EEA7B8] p-4">
              <div className="flex items-center gap-1.5 text-xs font-semibold text-[#171615]">
                <IndianRupee className="h-3.5 w-3.5"/>
                Estimated NRW Cost
              </div>
              <div className="mt-2.5 font-mono text-lg font-bold tabular-nums text-[#171615]">
                {formatInr(nrw.estimated_total_cost_inr)}
              </div>
              <div className="mt-1 font-mono text-[11px] text-[#171615]/75">
                {formatInr(nrw.estimated_cost_per_hr_inr)}/hr ·{" "}
                {nrw.estimated_volume_lost_liters.toLocaleString("en-IN")} L
              </div>
            </div>
          </div>

          {/* Compact Operational Details Strip */}
          <div className="mt-3.5 flex flex-wrap items-center justify-between gap-2 rounded-2xl border border-[#ECE7DE] bg-[#F7F4EE]/80 px-4 py-2.5 font-mono text-[11px] text-[#6F6A63]">
            <span>
              Endpoints:{" "}
              <strong className="text-[#171615]">
                {iso.target_endpoints[0]} ↔ {iso.target_endpoints[1]}
              </strong>{" "}
              ({iso.target_pipe_length_m.toFixed(1)} m)
            </span>
            <span>
              Nearby Valves (≤2 hops):{" "}
              <strong className="text-[#171615]">
                {iso.nearby_network_valves.length > 0
                  ? iso.nearby_network_valves.join(", ")
                  : "None (isolate via junction valves)"}
              </strong>
            </span>
            {iso.is_hydraulic_bridge && (
              <span className="inline-flex items-center gap-1 font-semibold text-[#8E2A35]">
                <AlertTriangle className="h-3.5 w-3.5"/>
                Bridge cuts {iso.bridge_downstream_junction_count} downstream nodes
              </span>
            )}
          </div>
        </>
      )}
    </section>
  );
}