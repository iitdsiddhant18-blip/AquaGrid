"use client";

import { AlertTriangle, CheckCircle2, Compass, Flame, Route } from "lucide-react";
import type { LeakAlert, LiveFrame } from "@/lib/types";

interface AlertSidebarProps {
  latestFrame: LiveFrame | null;
  alerts: LeakAlert[];
  selectedAlertId: number | null;
  onSelectAlert: (alert: LeakAlert) => void;
  onSelectLink: (linkId: string) => void;
  onAcknowledgeAlert: (alertId: number) => void;
}

export default function AlertSidebar({
  latestFrame,
  alerts,
  selectedAlertId,
  onSelectAlert,
  onSelectLink,
  onAcknowledgeAlert,
}: AlertSidebarProps) {
  const suspects = latestFrame?.top_suspects ?? [];
  const alpha = latestFrame?.alpha ?? 8.0;

  return (
    <aside className="flex flex-col gap-4">
      {/* Live Top-5 Suspect Pipes */}
      <section className="rounded-[24px] border border-[#E6E0D6] bg-[#FCFBF8] p-5 shadow-[0_2px_12px_rgba(23,22,21,0.04)]">
        <div className="mb-3.5 flex items-center justify-between">
          <div className="flex items-center gap-2.5">
            <span className="flex h-8 w-8 items-center justify-center rounded-full bg-[#171615] text-[#FCFBF8]">
              <Flame className="h-4 w-4"/>
            </span>
            <h2 className="text-sm font-bold text-[#171615]">Suspect Pipes</h2>
          </div>
          <span className="rounded-full bg-[#F2EEE6] px-2.5 py-0.5 font-mono text-[11px] font-semibold text-[#171615]">
            α = {alpha.toFixed(1)}
          </span>
        </div>

        {suspects.length === 0 ? (
          <p className="rounded-2xl border border-dashed border-[#DFD8CC] bg-[#F7F4EE]/60 p-3.5 text-xs text-[#6F6A63]">
            Awaiting telemetry frames. Start the burst replay to rank suspect pipes live.
          </p>
        ) : (
          <div className="space-y-2">
            {suspects.map((item) => {
              const pct = Math.min(
                100,
                Math.round((item.score / Math.max(alpha * 2, 1)) * 100)
              );
              const overThreshold = item.score > alpha;
              return (
                <button
                  key={item.link_id}
                  type="button"
                  onClick={() => onSelectLink(item.link_id)}
                  className="group block w-full rounded-2xl border border-[#ECE7DE] bg-[#F7F4EE]/70 px-3 py-2.5 text-left transition hover:border-[#171615]/30 hover:bg-[#F2EEE6]"
                >
                  <div className="mb-1.5 flex items-center justify-between font-mono text-xs">
                    <span className="font-bold text-[#171615]">{item.link_id}</span>
                    <span
                      className={
                        overThreshold
                          ? "font-bold text-[#C53030]"
                          : "font-semibold text-[#6F6A63]"
                      }
                    >
                      z = {item.score.toFixed(2)}
                    </span>
                  </div>
                  <div className="h-2 w-full overflow-hidden rounded-full bg-[#E6E0D6]">
                    <div
                      className={`h-full rounded-full ${
                        overThreshold ? "bg-[#EEA7B8]" : "bg-[#EED2A5]"
                      }`}
                      style={{ width: `${Math.max(6, pct)}%` }}
                    />
                  </div>
                </button>
              );
            })}
          </div>
        )}
      </section>

      {/* Persisted Leak Alerts */}
      <section className="flex flex-1 flex-col rounded-[24px] border border-[#E6E0D6] bg-[#FCFBF8] p-5 shadow-[0_2px_12px_rgba(23,22,21,0.04)]">
        <div className="mb-3.5 flex items-center justify-between">
          <div className="flex items-center gap-2.5">
            <span className="flex h-8 w-8 items-center justify-center rounded-full bg-[#171615] text-[#FCFBF8]">
              <AlertTriangle className="h-4 w-4"/>
            </span>
            <h2 className="text-sm font-bold text-[#171615]">
              Leak Alerts ({alerts.length})
            </h2>
          </div>
          <span className="rounded-full bg-[#E8B8A2]/50 px-2.5 py-0.5 font-mono text-[10px] font-semibold text-[#171615]">
            Live Feed
          </span>
        </div>

        {alerts.length === 0 ? (
          <p className="rounded-2xl border border-dashed border-[#DFD8CC] bg-[#F7F4EE]/60 p-4 text-xs text-[#6F6A63]">
            No leak alerts recorded yet.
          </p>
        ) : (
          <div
            data-lenis-prevent
            className="no-scrollbar max-h-[430px] space-y-2.5 overflow-y-auto pr-1"
          >
            {alerts.map((alert) => {
              const selected = alert.id === selectedAlertId;
              return (
                <div
                  key={alert.id}
                  className={`rounded-2xl border p-3.5 transition ${
                    selected
                      ? "border-[#171615] bg-[#F2EEE6]"
                      : "border-[#ECE7DE] bg-[#F7F4EE]/70"
                  }`}
                >
                  <div className="flex items-start justify-between gap-2">
                    <div>
                      <div className="flex items-center gap-2 font-mono text-xs">
                        <span className="font-bold text-[#171615]">
                          {alert.flagged_link_id}
                        </span>
                        <span className="rounded-full bg-[#EEA7B8] px-2 py-0.5 text-[10px] font-semibold text-[#171615]">
                          z = {alert.score.toFixed(2)}
                        </span>
                        <span className="text-[11px] text-[#6F6A63]">#{alert.id}</span>
                      </div>
                      <div className="mt-1 font-mono text-[11px] text-[#6F6A63]">
                        {alert.reading_timestamp
                          .replace("T", " ")
                          .replace("+00:00", " UTC")}
                      </div>
                    </div>

                    {alert.acknowledged ? (
                      <span className="inline-flex items-center gap-1 rounded-full bg-[#A6C5ED] px-2.5 py-0.5 font-mono text-[10px] font-semibold text-[#171615]">
                        <CheckCircle2 className="h-3 w-3"/>
                        Ack
                      </span>
                    ) : (
                      <button
                        type="button"
                        onClick={() => onAcknowledgeAlert(alert.id)}
                        className="rounded-full border border-[#D8D0C3] bg-[#FCFBF8] px-2.5 py-0.5 text-[11px] font-semibold text-[#171615] transition hover:bg-[#171615] hover:text-[#FCFBF8]"
                      >
                        Acknowledge
                      </button>
                    )}
                  </div>

                  {alert.route && alert.route.total_distance_m > 0 && (
                    <div className="mt-2.5 flex items-center justify-between border-t border-[#E6E0D6] pt-2 font-mono text-[11px] text-[#6F6A63]">
                      <span className="inline-flex items-center gap-1.5 text-[#171615]">
                        <Route className="h-3.5 w-3.5 text-[#245A36]"/>
                        {alert.route.total_distance_m.toFixed(0)} m ·{" "}
                        {alert.route.estimated_travel_minutes.toFixed(1)} min
                      </span>
                      <button
                        type="button"
                        onClick={() => onSelectAlert(alert)}
                        className="inline-flex items-center gap-1 font-sans text-xs font-semibold text-[#171615] hover:underline"
                      >
                        <Compass className="h-3.5 w-3.5"/>
                        Show Route
                      </button>
                    </div>
                  )}
                </div>
              );
            })}
          </div>
        )}
      </section>
    </aside>
  );
}
