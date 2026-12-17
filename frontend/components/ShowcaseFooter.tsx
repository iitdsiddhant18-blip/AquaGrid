"use client";

import Link from "next/link";
import AquaGridLogo from "@/components/AquaGridLogo";
import type { EvaluationReport, NetworkTopology } from "@/lib/types";

interface ShowcaseFooterProps {
  topology: NetworkTopology | null;
  evaluation: EvaluationReport | null;
}

export default function ShowcaseFooter({
  topology,
  evaluation,
}: ShowcaseFooterProps) {
  const shortH = evaluation?.config.adaptive_short_window_hours;
  const baseH = evaluation?.config.adaptive_baseline_window_hours;
  const maxDist = evaluation?.config.battledim_max_distance_m;
  const lockedAlpha =
    evaluation?.validation_2018_selection.adaptive_edge_residual.selected_alpha;

  return (
    <footer className="border-t border-white/[0.08] bg-[#05080D]">
      <div className="mx-auto max-w-[1380px] px-5 py-12 sm:px-8">
        <div className="grid grid-cols-1 gap-10 md:grid-cols-[minmax(0,1.4fr)_minmax(0,1fr)_minmax(0,0.8fr)]">
          {/* Brand Identity */}
          <div className="space-y-3">
            <div className="flex items-center gap-2.5">
              <AquaGridLogo className="h-8 w-8 shrink-0"/>
              <span className="text-sm font-bold tracking-tight text-[#F8FAFC]">
                AquaGrid
              </span>
            </div>
            <p className="max-w-sm text-xs leading-relaxed text-[#7D899D]">
              Graph-based leak localization, shortest-path dispatch routing, and authenticated
              telemetry defense for municipal water distribution networks.
            </p>
          </div>

          {/* Non-Repeating Calibration & Dispatch Rules (Live from API) */}
          <div>
            <h3 className="font-mono text-[11px] font-semibold uppercase tracking-[0.16em] text-[#94A3B8]">
              Evaluation &amp; Dispatch Rules
            </h3>
            <dl className="mt-3 space-y-2 font-mono text-xs">
              <div className="flex items-center justify-between gap-4">
                <dt className="text-[#64748B]">Adaptive Window</dt>
                <dd className="tabular-nums text-[#E2E8F0]">
                  {shortH && baseH ? `${shortH}h vs ${baseH}h` : "—"}
                </dd>
              </div>
              <div className="flex items-center justify-between gap-4">
                <dt className="text-[#64748B]">Spatial Match Rule</dt>
                <dd className="tabular-nums text-[#E2E8F0]">
                  {maxDist ? `≤ ${maxDist} m` : "—"}
                </dd>
              </div>
              <div className="flex items-center justify-between gap-4">
                <dt className="text-[#64748B]">2018 Locked Threshold</dt>
                <dd className="tabular-nums text-[#E2E8F0]">
                  {lockedAlpha !== undefined ? `α = ${lockedAlpha.toFixed(1)}` : "—"}
                </dd>
              </div>
              <div className="flex items-center justify-between gap-4">
                <dt className="text-[#64748B]">Dispatch Origin</dt>
                <dd className="tabular-nums text-[#E2E8F0]">
                  {topology ? `Depot ${topology.depot_node_id}` : "—"}
                </dd>
              </div>
            </dl>
          </div>

          {/* Section Navigation */}
          <div>
            <h3 className="font-mono text-[11px] font-semibold uppercase tracking-[0.16em] text-[#94A3B8]">
              Navigation
            </h3>
            <ul className="mt-3 space-y-2 text-xs text-[#7D899D]">
              <li>
                <a href="#subterranean-grid" className="transition hover:text-[#F8FAFC]">
                  Subsurface Mesh
                </a>
              </li>
              <li>
                <a href="#build-pipeline" className="transition hover:text-[#F8FAFC]">
                  Engineering Stages
                </a>
              </li>
              <li>
                <a href="#system-scope" className="transition hover:text-[#F8FAFC]">
                  System Scope
                </a>
              </li>
              <li>
                <Link className="transition hover:text-[#F8FAFC]" href="/console">
                  Workspace
                </Link>
              </li>
            </ul>
          </div>
        </div>

        <div className="mt-10 flex flex-wrap items-center justify-between gap-3 border-t border-white/[0.07] pt-5 font-mono text-[11px] text-[#64748B]">
          <span>
            {topology
              ? `Nominal Hydraulic Model · ${topology.inp_file}`
              : "Nominal Hydraulic Model"}
          </span>
          <span>
            {evaluation?.protocol ?? "Zero-leakage 2018 calibration · Blind 2019 verification"}
          </span>
        </div>
      </div>
    </footer>
  );
}
