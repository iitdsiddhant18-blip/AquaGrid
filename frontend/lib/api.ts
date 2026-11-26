import { getFrontendConfig } from "@/lib/config";
import type {
  AlertsResponse,
  DispatchRoute,
  EvaluationReport,
  LeakAlert,
  LiveFrame,
  NetworkTopology,
  SecurityAuditLog,
  SecurityAuditSummary,
  ServiceHealthMap,
  TamperDemoResponse,
  TamperScenarioInfo,
} from "@/lib/types";

async function fetchJson<T>(url: string, init?: RequestInit): Promise<T> {
  const resp = await fetch(url, {
    ...init,
    cache: "no-store",
    headers: {
      "Content-Type": "application/json",
      ...(init?.headers ?? {}),
    },
  });
  if (!resp.ok) {
    const detail = await resp.text().catch(() => "");
    throw new Error(`HTTP ${resp.status} from ${url}: ${detail || resp.statusText}`);
  }
  return (await resp.json()) as T;
}

export async function fetchTopology(): Promise<NetworkTopology> {
  const { alertingApiUrl } = getFrontendConfig();
  return fetchJson<NetworkTopology>(`${alertingApiUrl}/api/v1/network/topology`);
}

export async function fetchLatestLiveFrame(): Promise<{
  frames_received: number;
  latest_frame: LiveFrame | null;
}> {
  const { alertingApiUrl } = getFrontendConfig();
  return fetchJson(`${alertingApiUrl}/api/v1/live/latest`);
}

export async function fetchAlerts(limit = 50): Promise<AlertsResponse> {
  const { alertingApiUrl } = getFrontendConfig();
  return fetchJson<AlertsResponse>(`${alertingApiUrl}/api/v1/alerts?limit=${limit}`);
}

export async function acknowledgeAlert(alertId: number): Promise<LeakAlert> {
  const { alertingApiUrl } = getFrontendConfig();
  const data = await fetchJson<{ alert: LeakAlert }>(
    `${alertingApiUrl}/api/v1/alerts/${alertId}/acknowledge`,
    { method: "PATCH" }
  );
  return data.alert;
}

export async function fetchDispatchRoute(linkId: string): Promise<DispatchRoute> {
  const { alertingApiUrl } = getFrontendConfig();
  const data = await fetchJson<{ route: DispatchRoute }>(
    `${alertingApiUrl}/api/v1/route/${encodeURIComponent(linkId)}`
  );
  return data.route;
}

export async function triggerBurstReplay(): Promise<{
  started: boolean;
  reason?: string;
  start_step?: number;
  limit?: number;
}> {
  const { detectionApiUrl, alertingApiUrl } = getFrontendConfig();
  await fetchJson(`${detectionApiUrl}/api/v1/detector/reset`, { method: "POST" });
  return fetchJson(`${alertingApiUrl}/api/v1/replay/start`, {
    method: "POST",
    body: JSON.stringify({}),
  });
}

export async function fetchEvaluationReport(): Promise<EvaluationReport> {
  const { alertingApiUrl } = getFrontendConfig();
  return fetchJson<EvaluationReport>(`${alertingApiUrl}/api/v1/evaluation/report`);
}

export async function fetchAuditLogs(
  limit = 50,
  status?: string
): Promise<{ count: number; logs: SecurityAuditLog[] }> {
  const { alertingApiUrl } = getFrontendConfig();
  const params = new URLSearchParams({ limit: String(limit) });
  if (status && status !== "ALL") {
    params.set("status", status);
  }
  return fetchJson(`${alertingApiUrl}/api/v1/audit/logs?${params.toString()}`);
}

export async function fetchAuditSummary(): Promise<SecurityAuditSummary> {
  const { alertingApiUrl } = getFrontendConfig();
  return fetchJson<SecurityAuditSummary>(`${alertingApiUrl}/api/v1/audit/summary`);
}

export async function fetchTamperScenarios(): Promise<TamperScenarioInfo[]> {
  const { ingestionApiUrl } = getFrontendConfig();
  const data = await fetchJson<{ scenarios: TamperScenarioInfo[] }>(
    `${ingestionApiUrl}/api/v1/security/scenarios`
  );
  return data.scenarios;
}

export async function triggerTamperDemo(
  scenario: string,
  targetSensorId?: string
): Promise<TamperDemoResponse> {
  const { ingestionApiUrl } = getFrontendConfig();
  return fetchJson<TamperDemoResponse>(`${ingestionApiUrl}/api/v1/security/tamper-demo`, {
    method: "POST",
    body: JSON.stringify({
      scenario,
      target_sensor_id: targetSensorId || null,
      nonce_prefix: "ui-tamper",
    }),
  });
}

export async function fetchServicesHealth(): Promise<ServiceHealthMap> {
  const { ingestionApiUrl, detectionApiUrl, alertingApiUrl } = getFrontendConfig();
  const probe = async (url: string): Promise<boolean> => {
    try {
      const res = await fetch(url, { cache: "no-store" });
      if (!res.ok) return false;
      const body = (await res.json()) as { status?: string };
      return body.status === "ok";
    } catch {
      return false;
    }
  };
  const [ingestion, detection, alerting] = await Promise.all([
    probe(`${ingestionApiUrl}/health`),
    probe(`${detectionApiUrl}/health`),
    probe(`${alertingApiUrl}/health`),
  ]);
  return { ingestion, detection, alerting };
}
