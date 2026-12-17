import { getFrontendConfig } from "@/lib/config";
import type {
  AlertsResponse,
  BurstCatalogResponse,
  DispatchRoute,
  EvaluationReport,
  LeakAlert,
  LeakImpactResponse,
  LiveFrame,
  NetworkTopology,
  ObservabilityReport,
  SecurityAuditLog,
  SecurityAuditSummary,
  ServiceHealthMap,
  TamperDemoResponse,
  TamperScenarioInfo,
  WhatIfRequest,
  WhatIfSummary,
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

export async function triggerBurstReplay(params?: {
  scenario_link_id?: string;
  start_step?: number;
  limit?: number;
  delay_ms?: number;
}): Promise<{
  started: boolean;
  reason?: string;
  start_step?: number;
  limit?: number;
}> {
  const { detectionApiUrl, alertingApiUrl, ingestionApiUrl } = getFrontendConfig();
  if (params?.scenario_link_id) {
    return fetchJson(`${ingestionApiUrl}/api/v1/replay/burst`, {
      method: "POST",
      body: JSON.stringify(params),
    });
  }
  await fetchJson(`${detectionApiUrl}/api/v1/detector/reset`, { method: "POST" });
  return fetchJson(`${alertingApiUrl}/api/v1/replay/start`, {
    method: "POST",
    body: JSON.stringify(params ?? {}),
  });
}

export async function fetchObservability(
  dropped?: string[]
): Promise<ObservabilityReport> {
  const { detectionApiUrl } = getFrontendConfig();
  const query = dropped && dropped.length > 0 ? `?dropped=${dropped.join(",")}` : "";
  return fetchJson<ObservabilityReport>(
    `${detectionApiUrl}/api/v1/detector/observability${query}`
  );
}

export async function updateSensorQuarantine(payload: {
  quarantine?: string[];
  restore?: string[];
  restore_all?: boolean;
}): Promise<ObservabilityReport> {
  const { detectionApiUrl } = getFrontendConfig();
  return fetchJson<ObservabilityReport>(
    `${detectionApiUrl}/api/v1/detector/quarantine`,
    {
      method: "POST",
      body: JSON.stringify(payload),
    }
  );
}

export async function fetchLinkIsolation(
  linkId: string,
  params?: {
    pressure_m?: number;
    leak_diameter_mm?: number;
    elapsed_hours?: number;
    tariff_inr_per_m3?: number;
  }
): Promise<LeakImpactResponse> {
  const { alertingApiUrl } = getFrontendConfig();
  const searchParams = new URLSearchParams();
  if (params?.pressure_m !== undefined) searchParams.set("pressure_m", String(params.pressure_m));
  if (params?.leak_diameter_mm !== undefined) searchParams.set("leak_diameter_mm", String(params.leak_diameter_mm));
  if (params?.elapsed_hours !== undefined) searchParams.set("elapsed_hours", String(params.elapsed_hours));
  if (params?.tariff_inr_per_m3 !== undefined) searchParams.set("tariff_inr_per_m3", String(params.tariff_inr_per_m3));
  const qs = searchParams.toString();
  return fetchJson<LeakImpactResponse>(
    `${alertingApiUrl}/api/v1/network/isolation/${encodeURIComponent(linkId)}${qs ? `?${qs}` : ""}`
  );
}

export async function fetchBurstCatalog(): Promise<BurstCatalogResponse> {
  const { ingestionApiUrl } = getFrontendConfig();
  return fetchJson<BurstCatalogResponse>(`${ingestionApiUrl}/api/v1/replay/catalog`);
}

export async function runWhatIfSimulation(
  payload: WhatIfRequest
): Promise<WhatIfSummary> {
  const { ingestionApiUrl } = getFrontendConfig();
  return fetchJson<WhatIfSummary>(`${ingestionApiUrl}/api/v1/simulate/whatif`, {
    method: "POST",
    body: JSON.stringify(payload),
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
