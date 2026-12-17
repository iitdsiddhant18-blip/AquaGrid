"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { Compass, Layers, RefreshCw, X } from "lucide-react";
import AlertSidebar from "@/components/AlertSidebar";
import IsolationImpactCard from "@/components/IsolationImpactCard";
import LTownCanvasMap from "@/components/LTownCanvasMap";
import LiveChartsPanel from "@/components/LiveChartsPanel";
import OverviewBento from "@/components/OverviewBento";
import ScorecardPanel from "@/components/ScorecardPanel";
import SecurityPanel from "@/components/SecurityPanel";
import SimulationLabPanel from "@/components/SimulationLabPanel";
import TopBar from "@/components/TopBar";
import {
  acknowledgeAlert,
  fetchAlerts,
  fetchAuditSummary,
  fetchDispatchRoute,
  fetchEvaluationReport,
  fetchLatestLiveFrame,
  fetchServicesHealth,
  fetchTopology,
  triggerBurstReplay,
} from "@/lib/api";
import { appendRollingHistory } from "@/lib/chartMath";
import type {
  DashboardTab,
  DispatchRoute,
  EvaluationReport,
  LeakAlert,
  LiveFrame,
  MapLayer,
  NetworkTopology,
  SecurityAuditSummary,
  ServiceHealthMap,
} from "@/lib/types";
import { useLiveStream } from "@/lib/useLiveStream";

const MAX_CHART_FRAMES = 120;
const CONSOLE_THEME_KEY = "aquagrid-console-theme";

export default function DashboardShell() {
  const [activeTab, setActiveTab] = useState<DashboardTab>("overview");
  const [darkMode, setDarkMode] = useState<boolean>(false);
  const [topology, setTopology] = useState<NetworkTopology | null>(null);
  const [latestFrame, setLatestFrame] = useState<LiveFrame | null>(null);
  const [frameHistory, setFrameHistory] = useState<LiveFrame[]>([]);
  const [alerts, setAlerts] = useState<LeakAlert[]>([]);
  const [evaluation, setEvaluation] = useState<EvaluationReport | null>(null);
  const [auditSummary, setAuditSummary] = useState<SecurityAuditSummary | null>(null);
  const [layer, setLayer] = useState<MapLayer>("evidence");
  const [activeRoute, setActiveRoute] = useState<DispatchRoute | null>(null);
  const [highlightedLinkId, setHighlightedLinkId] = useState<string | null>(null);
  const [selectedAlertId, setSelectedAlertId] = useState<number | null>(null);
  const [health, setHealth] = useState<ServiceHealthMap>({
    ingestion: false,
    detection: false,
    alerting: false,
  });
  const [replaying, setReplaying] = useState<boolean>(false);
  const [banner, setBanner] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  useEffect(() => {
    try {
      const saved = window.localStorage.getItem(CONSOLE_THEME_KEY);
      if (saved === "dark") {
        setDarkMode(true);
      }
    } catch {
      // Ignore storage access errors
    }
  }, []);

  const handleToggleTheme = () => {
    setDarkMode((prev) => {
      const next = !prev;
      try {
        window.localStorage.setItem(CONSOLE_THEME_KEY, next ? "dark" : "light");
      } catch {
        // Ignore storage write errors
      }
      return next;
    });
  };

  const sensorIds = useMemo(() => {
    if (!topology) return [];
    return topology.nodes.filter((n) => n.is_sensor).map((n) => n.id);
  }, [topology]);

  const pushFrame = useCallback((frame: LiveFrame) => {
    setLatestFrame(frame);
    setFrameHistory((prev) => {
      const last = prev[prev.length - 1];
      if (last && last.reading_timestamp === frame.reading_timestamp) {
        return prev;
      }
      return appendRollingHistory(prev, frame, MAX_CHART_FRAMES);
    });
  }, []);

  const loadInitialData = useCallback(async () => {
    setErrorMsg(null);
    try {
      const [topo, latest, alertsResp, evalResp, auditResp, svcHealth] = await Promise.all([
        fetchTopology(),
        fetchLatestLiveFrame(),
        fetchAlerts(50),
        fetchEvaluationReport(),
        fetchAuditSummary(),
        fetchServicesHealth(),
      ]);
      setTopology(topo);
      if (latest.latest_frame) {
        pushFrame(latest.latest_frame);
      }
      setAlerts(alertsResp.alerts);
      setEvaluation(evalResp);
      setAuditSummary(auditResp);
      setHealth(svcHealth);

      if (alertsResp.alerts.length > 0 && !activeRoute) {
        const newest = alertsResp.alerts[0];
        setSelectedAlertId(newest.id);
        setHighlightedLinkId(newest.flagged_link_id);
        if (newest.route?.coordinates?.length) {
          setActiveRoute(newest.route);
        }
      }
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to connect to AquaGrid services.");
    }
  }, [activeRoute, pushFrame]);

  useEffect(() => {
    void loadInitialData();
    const timer = setInterval(() => {
      void fetchServicesHealth().then(setHealth);
    }, 10000);
    return () => clearInterval(timer);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const wsStatus = useLiveStream({
    onFrame: pushFrame,
    onAlert: useCallback((alert: LeakAlert) => {
      setAlerts((prev) => [alert, ...prev.filter((a) => a.id !== alert.id)].slice(0, 50));
      setSelectedAlertId(alert.id);
      setHighlightedLinkId(alert.flagged_link_id);
      if (alert.route?.coordinates?.length) {
        setActiveRoute(alert.route);
      }
      setBanner(
        `Leak Alert #${alert.id}: Pipe ${alert.flagged_link_id} (z = ${alert.score.toFixed(
          2
        )}) — Route ${alert.route.total_distance_m.toFixed(0)} m from ${alert.route.depot_node_id}.`
      );
    }, []),
    onAlertAcknowledged: useCallback((updated: LeakAlert) => {
      setAlerts((prev) => prev.map((a) => (a.id === updated.id ? updated : a)));
    }, []),
  });

  const handleSelectLink = async (linkId: string) => {
    setErrorMsg(null);
    try {
      const route = await fetchDispatchRoute(linkId);
      setHighlightedLinkId(linkId);
      setActiveRoute(route);
      setSelectedAlertId(null);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : `Failed to route to ${linkId}`);
    }
  };

  const handleInspectLinkOnMap = (linkId: string) => {
    setActiveTab("live");
    void handleSelectLink(linkId);
  };

  const handleSelectAlert = (alert: LeakAlert) => {
    setSelectedAlertId(alert.id);
    setHighlightedLinkId(alert.flagged_link_id);
    if (alert.route?.coordinates?.length) {
      setActiveRoute(alert.route);
    } else {
      void handleSelectLink(alert.flagged_link_id);
    }
  };

  const handleAcknowledge = async (alertId: number) => {
    try {
      const updated = await acknowledgeAlert(alertId);
      setAlerts((prev) => prev.map((a) => (a.id === updated.id ? updated : a)));
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to acknowledge alert.");
    }
  };

  const handleReplayBurst = async () => {
    setErrorMsg(null);
    setBanner(null);
    setFrameHistory([]);
    setReplaying(true);
    try {
      const res = await triggerBurstReplay();
      if (!res.started) {
        setBanner(res.reason ?? "Replay is already running.");
      } else {
        setBanner(
          `Streaming ${res.limit ?? 80} frames from Jan 2019 (step ${res.start_step ?? 4284}).`
        );
      }
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to start burst replay.");
    } finally {
      setTimeout(() => setReplaying(false), 3500);
    }
  };

  const handleReplayScenario = async (scenarioLinkId: string) => {
    setErrorMsg(null);
    setBanner(null);
    setFrameHistory([]);
    setActiveTab("live");
    setReplaying(true);
    try {
      const res = await triggerBurstReplay({ scenario_link_id: scenarioLinkId });
      if (!res.started) {
        setBanner(res.reason ?? "Replay is already running.");
      } else {
        setBanner(
          `Streaming ${res.limit ?? 80} frames for 2019 burst ${scenarioLinkId} (step ${res.start_step ?? 0}).`
        );
      }
    } catch (err) {
      setErrorMsg(
        err instanceof Error ? err.message : `Failed to replay burst ${scenarioLinkId}.`
      );
    } finally {
      setTimeout(() => setReplaying(false), 3500);
    }
  };

  return (
    <div
      className={`min-h-screen bg-[#F3EFE7] text-[#171615] transition-colors duration-200 ${
        darkMode ? "console-dark" : ""
      }`}
    >
      <TopBar
        activeTab={activeTab}
        wsStatus={wsStatus}
        health={health}
        replaying={replaying}
        darkMode={darkMode}
        onSelectTab={setActiveTab}
        onReplayBurst={handleReplayBurst}
        onRefresh={() => void loadInitialData()}
        onToggleTheme={handleToggleTheme}
      />

      <main className="mx-auto max-w-[1440px] space-y-5 px-5 py-6 sm:px-8">
        {errorMsg && (
          <div className="flex items-center justify-between rounded-2xl border border-[#F0D5D8] bg-[#FCEEEF] px-4 py-3 text-xs text-[#8E2A35]">
            <span className="font-mono">{errorMsg}</span>
            <button
              type="button"
              onClick={() => void loadInitialData()}
              className="inline-flex items-center gap-1 rounded-full bg-[#8E2A35] px-3 py-1 text-white"
            >
              <RefreshCw className="h-3 w-3" />
              Retry
            </button>
          </div>
        )}

        {banner && (
          <div className="flex items-center justify-between rounded-2xl border border-[#D4E2F4] bg-[#EDF4FC] px-4 py-3 text-xs text-[#234E82]">
            <span className="font-mono">{banner}</span>
            <button
              type="button"
              onClick={() => setBanner(null)}
              aria-label="Dismiss notification"
              className="text-[#234E82] hover:opacity-70"
            >
              <X className="h-4 w-4" />
            </button>
          </div>
        )}

        {activeTab === "overview" && (
          <OverviewBento
            topology={topology}
            latestFrame={latestFrame}
            alerts={alerts}
            evaluation={evaluation}
            auditSummary={auditSummary}
            health={health}
            wsStatus={wsStatus}
            replaying={replaying}
            onNavigate={setActiveTab}
            onReplayBurst={handleReplayBurst}
            onInspectLinkOnMap={handleInspectLinkOnMap}
          />
        )}

        {activeTab === "live" && (
          <>
            <section className="grid grid-cols-1 gap-4 xl:grid-cols-[minmax(0,1fr)_360px]">
              <div className="space-y-3">
                <div className="flex flex-wrap items-center justify-between gap-2 rounded-[20px] border border-[#E6E0D6] bg-[#FCFBF8] px-4 py-2.5">
                  <div className="flex flex-wrap items-center gap-1.5">
                    <span className="mr-1 inline-flex items-center gap-1 text-xs font-medium text-[#6F6A63]">
                      <Layers className="h-3.5 w-3.5" />
                      Layer:
                    </span>
                    {(
                      [
                        ["evidence", "Leak Evidence"],
                        ["residual", "Node Residual"],
                        ["pressure", "Pressure Estimate"],
                      ] as [MapLayer, string][]
                    ).map(([key, label]) => (
                      <button
                        key={key}
                        type="button"
                        onClick={() => setLayer(key)}
                        className={`rounded-full px-3 py-1 text-xs font-semibold transition ${
                          layer === key
                            ? "bg-[#171615] text-[#FCFBF8]"
                            : "bg-[#F2EEE6] text-[#6F6A63] hover:text-[#171615]"
                        }`}
                      >
                        {label}
                      </button>
                    ))}
                  </div>

                  {activeRoute && (
                    <div className="flex flex-wrap items-center gap-2 font-mono text-xs text-[#245A36]">
                      <Compass className="h-3.5 w-3.5" />
                      <span>
                        {activeRoute.depot_node_id} → {activeRoute.arrival_node_id} (
                        {activeRoute.target_link_id}): {activeRoute.total_distance_m.toFixed(1)} m
                      </span>
                      <button
                        type="button"
                        onClick={() => {
                          setActiveRoute(null);
                          setHighlightedLinkId(null);
                          setSelectedAlertId(null);
                        }}
                        className="rounded-full border border-[#E6E0D6] px-2 py-0.5 text-[10px] text-[#6F6A63] hover:bg-[#F2EEE6]"
                      >
                        Clear
                      </button>
                    </div>
                  )}
                </div>

                {topology ? (
                  <LTownCanvasMap
                    topology={topology}
                    layer={layer}
                    latestFrame={latestFrame}
                    activeRoute={activeRoute}
                    highlightedLinkId={highlightedLinkId}
                    darkMode={darkMode}
                    onSelectLink={(linkId) => void handleSelectLink(linkId)}
                  />
                ) : (
                  <div className="flex h-[520px] items-center justify-center rounded-[24px] border border-dashed border-[#DFD8CC] bg-[#FCFBF8] font-mono text-xs text-[#6F6A63]">
                    Loading L-Town topology...
                  </div>
                )}
              </div>

              <AlertSidebar
                latestFrame={latestFrame}
                alerts={alerts}
                selectedAlertId={selectedAlertId}
                onSelectAlert={handleSelectAlert}
                onSelectLink={(linkId) => void handleSelectLink(linkId)}
                onAcknowledgeAlert={(id) => void handleAcknowledge(id)}
              />
            </section>

            <IsolationImpactCard linkId={highlightedLinkId} />

            <LiveChartsPanel history={frameHistory} darkMode={darkMode} />
          </>
        )}

        {activeTab === "scorecard" && (
          <ScorecardPanel onInspectLinkOnMap={handleInspectLinkOnMap} />
        )}

        {activeTab === "security" && <SecurityPanel sensorIds={sensorIds} />}

        {activeTab === "simulation" && (
          <SimulationLabPanel
            topology={topology}
            sensorIds={sensorIds}
            replaying={replaying}
            onInspectLinkOnMap={handleInspectLinkOnMap}
            onReplayScenario={(linkId) => void handleReplayScenario(linkId)}
          />
        )}
      </main>
    </div>
  );
}
