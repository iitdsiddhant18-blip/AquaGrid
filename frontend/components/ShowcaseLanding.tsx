"use client";

import { useEffect, useState } from "react";
import { BarChart3, Compass, ShieldAlert } from "lucide-react";
import LandingHeader from "@/components/LandingHeader";
import PhaseScrollTerminal from "@/components/PhaseScrollTerminal";
import ShowcaseFooter from "@/components/ShowcaseFooter";
import UndergroundNetworkHero from "@/components/UndergroundNetworkHero";
import {
  fetchEvaluationReport,
  fetchTamperScenarios,
  fetchTopology,
} from "@/lib/api";
import type {
  EvaluationReport,
  NetworkTopology,
  TamperScenarioInfo,
} from "@/lib/types";

export default function ShowcaseLanding() {
  const [topology, setTopology] = useState<NetworkTopology | null>(null);
  const [evaluation, setEvaluation] = useState<EvaluationReport | null>(null);
  const [scenarios, setScenarios] = useState<TamperScenarioInfo[]>([]);

  useEffect(() => {
    let active = true;
    const loadSummary = async () => {
      const [topoRes, evalRes, scenRes] = await Promise.allSettled([
        fetchTopology(),
        fetchEvaluationReport(),
        fetchTamperScenarios(),
      ]);
      if (!active) return;
      if (topoRes.status === "fulfilled") setTopology(topoRes.value);
      if (evalRes.status === "fulfilled") setEvaluation(evalRes.value);
      if (scenRes.status === "fulfilled") setScenarios(scenRes.value);
    };

    void loadSummary();
    return () => {
      active = false;
    };
  }, []);

  const cmp = evaluation?.benchmark_2019_comparison;
  const authReplayCount = scenarios.filter((s) => s.expected_status === "REJECTED").length;
  const physicsSpoofCount = scenarios.filter((s) => s.expected_status === "FLAGGED_SPOOF").length;

  return (
    <div className="min-h-screen bg-[#070A0F] text-[#F8FAFC]">
      <LandingHeader/>

      <main>
        <UndergroundNetworkHero evaluation={evaluation} scenarios={scenarios} topology={topology} />

        <PhaseScrollTerminal/>

        {/* Architectural Scope & Verified Benchmark Summary (Live console alerts stay in /console) */}
        <section id="system-scope" className="bg-[#070A0F] py-20">
          <div className="mx-auto max-w-[1380px] px-5 sm:px-8">
            <div className="mb-8">
              <p className="font-mono text-xs uppercase tracking-[0.18em] text-[#34D399]">
                System Scope
              </p>
              <h2 className="mt-2 text-2xl font-bold tracking-tight text-[#F8FAFC] sm:text-3xl">
                Hydraulic Coverage &amp; Verification
              </h2>
            </div>

            <div className="grid grid-cols-1 gap-5 md:grid-cols-3">
              {/* Card 1: Network Scale */}
              <div className="rounded-[22px] border border-white/[0.10] bg-[#0D121C] p-6">
                <div className="flex items-center justify-between">
                  <Compass className="h-5 w-5 text-[#38BDF8]"/>
                  <span className="font-mono text-[11px] text-[#7D899D]">
                    {topology?.inp_file ?? "—"}
                  </span>
                </div>
                <h3 className="mt-4 text-base font-bold text-[#F8FAFC]">
                  Hydraulic Graph Scale
                </h3>
                <dl className="mt-4 divide-y divide-white/[0.06] font-mono text-xs">
                  <div className="flex justify-between py-2">
                    <dt className="text-[#7D899D]">Total Pipe Span</dt>
                    <dd className="tabular-nums text-[#F8FAFC]">
                      {topology ? `${topology.total_pipe_length_km} km` : "—"}
                    </dd>
                  </div>
                  <div className="flex justify-between py-2">
                    <dt className="text-[#7D899D]">Pressure Sensors</dt>
                    <dd className="tabular-nums text-[#F8FAFC]">
                      {topology ? `${topology.num_sensors} nodes` : "—"}
                    </dd>
                  </div>
                  <div className="flex justify-between py-2">
                    <dt className="text-[#7D899D]">Graph Connectivity</dt>
                    <dd className="tabular-nums text-[#34D399]">
                      {topology ? "Single Component" : "—"}
                    </dd>
                  </div>
                </dl>
              </div>

              {/* Card 2: Blind 2019 Benchmark */}
              <div className="rounded-[22px] border border-white/[0.10] bg-[#0D121C] p-6">
                <div className="flex items-center justify-between">
                  <BarChart3 className="h-5 w-5 text-[#A78BFA]"/>
                  <span className="font-mono text-[11px] text-[#7D899D]">
                    2019 Blind Split
                  </span>
                </div>
                <h3 className="mt-4 text-base font-bold text-[#F8FAFC]">
                  Detector Comparison
                </h3>
                <dl className="mt-4 divide-y divide-white/[0.06] font-mono text-xs">
                  <div className="flex justify-between py-2">
                    <dt className="text-[#7D899D]">Adaptive Edge-Residual</dt>
                    <dd className="tabular-nums text-[#34D399]">
                      {cmp
                        ? `${(cmp.adaptive_edge_residual.recall_tpr * 100).toFixed(2)}% (${cmp.adaptive_edge_residual.tp}/23)`
                        : "—"}
                    </dd>
                  </div>
                  <div className="flex justify-between py-2">
                    <dt className="text-[#7D899D]">Hotelling T² Baseline</dt>
                    <dd className="tabular-nums text-[#F8FAFC]">
                      {cmp
                        ? `${(cmp.adaptive_hotelling_t2.recall_tpr * 100).toFixed(2)}% (${cmp.adaptive_hotelling_t2.tp}/23)`
                        : "—"}
                    </dd>
                  </div>
                  <div className="flex justify-between py-2">
                    <dt className="text-[#7D899D]">Static Ablation</dt>
                    <dd className="tabular-nums text-[#94A3B8]">
                      {cmp
                        ? `${(cmp.static_edge_residual_part2a.recall_tpr * 100).toFixed(2)}% (${cmp.static_edge_residual_part2a.tp}/23)`
                        : "—"}
                    </dd>
                  </div>
                </dl>
              </div>

              {/* Card 3: Security Defense Coverage */}
              <div className="rounded-[22px] border border-white/[0.10] bg-[#0D121C] p-6">
                <div className="flex items-center justify-between">
                  <ShieldAlert className="h-5 w-5 text-[#F472B6]"/>
                  <span className="font-mono text-[11px] text-[#7D899D]">
                    STRIDE Model
                  </span>
                </div>
                <h3 className="mt-4 text-base font-bold text-[#F8FAFC]">
                  Ingestion Defense Layers
                </h3>
                <dl className="mt-4 divide-y divide-white/[0.06] font-mono text-xs">
                  <div className="flex justify-between py-2">
                    <dt className="text-[#7D899D]">Auth &amp; Replay Guards</dt>
                    <dd className="tabular-nums text-[#F8FAFC]">
                      {scenarios.length > 0 ? `${authReplayCount} rules` : "—"}
                    </dd>
                  </div>
                  <div className="flex justify-between py-2">
                    <dt className="text-[#7D899D]">Physics &amp; Spoof Guards</dt>
                    <dd className="tabular-nums text-[#F8FAFC]">
                      {scenarios.length > 0 ? `${physicsSpoofCount} rules` : "—"}
                    </dd>
                  </div>
                  <div className="flex justify-between py-2">
                    <dt className="text-[#7D899D]">Signature Scheme</dt>
                    <dd className="tabular-nums text-[#38BDF8]">HMAC-SHA256</dd>
                  </div>
                </dl>
              </div>
            </div>
          </div>
        </section>
      </main>

      <ShowcaseFooter evaluation={evaluation} topology={topology} />
    </div>
  );
}
