"use client";

import Link from "next/link";
import { ArrowUpRight, Compass, Layers, ShieldAlert } from "lucide-react";
import LandingHeader from "@/components/LandingHeader";
import PhaseScrollTerminal from "@/components/PhaseScrollTerminal";
import UndergroundNetworkHero from "@/components/UndergroundNetworkHero";

const WORKSPACE_PILLARS = [
  {
    title: "Spatial Residual Localization",
    detail:
      "Inspect 785 junctions and 909 pipes across three diagnostic canvas layers with live WebSocket telemetry.",
    icon: Layers,
    accent: "text-[#38BDF8]",
  },
  {
    title: "Shortest-Path Dispatch",
    detail:
      "Click any pipe or persisted leak alert to plot weighted Dijkstra crew paths and travel ETAs from depot n1.",
    icon: Compass,
    accent: "text-[#34D399]",
  },
  {
    title: "Authenticated Telemetry Gate",
    detail:
      "Trigger all seven cryptographic, replay, range, spike, and flat-line tampering checks against live ingestion.",
    icon: ShieldAlert,
    accent: "text-[#F472B6]",
  },
];

export default function ShowcaseLanding() {
  return (
    <div className="min-h-screen bg-[#070A0F] text-[#F8FAFC]">
      <LandingHeader/>

      <main>
        <UndergroundNetworkHero/>
        <PhaseScrollTerminal/>

        {/* Closing Workspace Entry Section */}
        <section id="workspace-entry" className="bg-[#070A0F] py-20">
          <div className="mx-auto max-w-[1380px] px-5 sm:px-8">
            <div className="rounded-[28px] border border-white/[0.10] bg-[#0D121C] p-8 sm:p-10">
              <div className="flex flex-wrap items-end justify-between gap-6">
                <div className="max-w-2xl">
                  <p className="font-mono text-xs uppercase tracking-[0.18em] text-[#34D399]">
                    Live Operations Workspace
                  </p>
                  <h2 className="mt-2 text-2xl font-bold tracking-tight text-[#F8FAFC] sm:text-3xl">
                    Inspect Real L-Town Telemetry in Real Time
                  </h2>
                  <p className="mt-2 text-sm leading-relaxed text-[#94A3B8]">
                    Step inside the full console to replay the January 2019 burst, switch between
                    light and dark themes, audit blind benchmark scores, and verify security defenses.
                  </p>
                </div>

                <Link className="inline-flex items-center gap-2 rounded-full bg-[#38BDF8] px-6 py-3 text-xs font-bold text-[#070A0F] transition hover:bg-[#7DD3FC]" href="/console">
                  Enter Operations Console
                  <ArrowUpRight className="h-4 w-4"/>
                </Link>
              </div>

              <div className="mt-8 grid grid-cols-1 gap-4 md:grid-cols-3">
                {WORKSPACE_PILLARS.map((item) => {
                  const Icon = item.icon;
                  return (
                    <div
                      key={item.title}
                      className="rounded-2xl border border-white/[0.08] bg-[#090D15] p-5"
                    >
                      <Icon className={`h-5 w-5 ${item.accent}`} />
                      <h3 className="mt-3 text-sm font-bold text-[#F8FAFC]">{item.title}</h3>
                      <p className="mt-1.5 text-xs leading-relaxed text-[#94A3B8]">
                        {item.detail}
                      </p>
                    </div>
                  );
                })}
              </div>
            </div>
          </div>
        </section>
      </main>
    </div>
  );
}
