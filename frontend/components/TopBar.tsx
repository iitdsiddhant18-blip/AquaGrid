"use client";

import Link from "next/link";
import { ArrowLeft, Moon, Play, Radio, RefreshCw, Sun } from "lucide-react";
import AquaGridLogo from "@/components/AquaGridLogo";
import type { DashboardTab, ServiceHealthMap } from "@/lib/types";
import type { WsStatus } from "@/lib/useLiveStream";

interface TopBarProps {
  activeTab: DashboardTab;
  wsStatus: WsStatus;
  health: ServiceHealthMap;
  replaying: boolean;
  darkMode: boolean;
  onSelectTab: (tab: DashboardTab) => void;
  onReplayBurst: () => void;
  onRefresh: () => void;
  onToggleTheme: () => void;
}

const NAV_ITEMS: { id: DashboardTab; label: string }[] = [
  { id: "overview", label: "Overview" },
  { id: "live", label: "Live Map" },
  { id: "scorecard", label: "Scorecard" },
  { id: "security", label: "Security" },
  { id: "simulation", label: "Simulation" },
];

export default function TopBar({
  activeTab,
  wsStatus,
  health,
  replaying,
  darkMode,
  onSelectTab,
  onReplayBurst,
  onRefresh,
  onToggleTheme,
}: TopBarProps) {
  const allHealthy = health.ingestion && health.detection && health.alerting;

  return (
    <header className="sticky top-0 z-30 border-b border-[#E6E0D6] bg-[#FCFBF8]/95 backdrop-blur">
      <div className="mx-auto flex max-w-[1440px] flex-wrap items-center justify-between gap-4 px-5 py-3.5 sm:px-8">
        <div className="flex items-center gap-3">
          <Link
            href="/"
            aria-label="Back to showcase"
            className="inline-flex h-8 w-8 items-center justify-center rounded-full border border-[#E6E0D6] bg-[#FCFBF8] text-[#171615] transition hover:bg-[#F2EEE6]"
          >
            <ArrowLeft className="h-3.5 w-3.5" />
          </Link>

          <button
            type="button"
            onClick={() => onSelectTab("overview")}
            className="flex items-center gap-2.5 text-left"
          >
            <AquaGridLogo className="h-9 w-9 shrink-0" />
            <div>
              <span className="block text-base font-bold tracking-tight text-[#171615]">
                AquaGrid
              </span>
              <span className="block font-mono text-[11px] text-[#6F6A63]">
                Operations Console
              </span>
            </div>
          </button>
        </div>

        <nav
          aria-label="Console navigation"
          className="flex flex-wrap items-center gap-1 rounded-full bg-[#F2EEE6] p-1"
        >
          {NAV_ITEMS.map((item) => {
            const active = activeTab === item.id;
            return (
              <button
                key={item.id}
                type="button"
                onClick={() => onSelectTab(item.id)}
                className={`rounded-full px-4 py-1.5 text-xs font-semibold transition ${
                  active
                    ? "bg-[#FCFBF8] text-[#171615] shadow-sm"
                    : "text-[#6F6A63] hover:text-[#171615]"
                }`}
              >
                {item.label}
              </button>
            );
          })}
        </nav>

        <div className="flex items-center gap-2">
          <span
            className={`hidden items-center gap-1.5 rounded-full border px-3 py-1.5 font-mono text-[11px] sm:inline-flex ${
              allHealthy
                ? "border-[#D7E4D8] bg-[#EEF6EF] text-[#245A36]"
                : "border-[#F0D5D8] bg-[#FCEEEF] text-[#8E2A35]"
            }`}
          >
            <span
              className={`h-1.5 w-1.5 rounded-full ${
                allHealthy ? "bg-[#2F855A]" : "bg-[#C53030]"
              }`}
            />
            {allHealthy ? "Services Online" : "Service Degraded"}
          </span>

          <span
            className={`inline-flex items-center gap-1.5 rounded-full border px-3 py-1.5 font-mono text-[11px] ${
              wsStatus === "connected"
                ? "border-[#D4E2F4] bg-[#EDF4FC] text-[#234E82]"
                : "border-[#EFE0C7] bg-[#FBF4E8] text-[#7D5718]"
            }`}
          >
            <Radio className={`h-3 w-3 ${wsStatus === "connected" ? "animate-pulse" : ""}`} />
            {wsStatus}
          </span>

          <button
            type="button"
            onClick={onToggleTheme}
            aria-label={darkMode ? "Switch to light theme" : "Switch to dark theme"}
            title={darkMode ? "Switch to light theme" : "Switch to dark theme"}
            className="inline-flex h-9 w-9 items-center justify-center rounded-full border border-[#E6E0D6] bg-[#FCFBF8] text-[#171615] transition hover:bg-[#F2EEE6]"
          >
            {darkMode ? <Sun className="h-4 w-4" /> : <Moon className="h-4 w-4" />}
          </button>

          <button
            type="button"
            onClick={onRefresh}
            aria-label="Refresh live data"
            className="inline-flex h-9 w-9 items-center justify-center rounded-full border border-[#E6E0D6] bg-[#FCFBF8] text-[#171615] transition hover:bg-[#F2EEE6]"
          >
            <RefreshCw className="h-4 w-4" />
          </button>

          <button
            type="button"
            onClick={onReplayBurst}
            disabled={replaying}
            className="inline-flex items-center gap-1.5 rounded-full bg-[#171615] px-4 py-2 text-xs font-semibold text-[#FCFBF8] transition hover:opacity-90 disabled:cursor-not-allowed disabled:opacity-60"
          >
            <Play className="h-3.5 w-3.5" />
            {replaying ? "Replaying..." : "Replay Burst"}
          </button>
        </div>
      </div>
    </header>
  );
}
