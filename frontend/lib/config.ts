export interface FrontendConfig {
  alertingApiUrl: string;
  alertingWsUrl: string;
  ingestionApiUrl: string;
  detectionApiUrl: string;
}

export function normalizeBaseUrl(raw: string | undefined, envName: string): string {
  const trimmed = (raw ?? "").trim();
  if (!trimmed) {
    throw new Error(
      `Missing required environment variable ${envName}. Copy frontend/.env.local.example to frontend/.env.local.`
    );
  }
  return trimmed.replace(/\/+$/, "");
}

export function getFrontendConfig(): FrontendConfig {
  return {
    alertingApiUrl: normalizeBaseUrl(
      process.env.NEXT_PUBLIC_ALERTING_API_URL,
      "NEXT_PUBLIC_ALERTING_API_URL"
    ),
    alertingWsUrl: normalizeBaseUrl(
      process.env.NEXT_PUBLIC_ALERTING_WS_URL,
      "NEXT_PUBLIC_ALERTING_WS_URL"
    ),
    ingestionApiUrl: normalizeBaseUrl(
      process.env.NEXT_PUBLIC_INGESTION_API_URL,
      "NEXT_PUBLIC_INGESTION_API_URL"
    ),
    detectionApiUrl: normalizeBaseUrl(
      process.env.NEXT_PUBLIC_DETECTION_API_URL,
      "NEXT_PUBLIC_DETECTION_API_URL"
    ),
  };
}
