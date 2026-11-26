# AquaGrid — STRIDE Threat Model

## 1. Context & Motivation

Digitised water distribution infrastructure is a real cyber-physical attack surface. In February 2021, unauthorised remote access to the SCADA system of the Oldsmar, Florida water treatment plant was used to alter sodium hydroxide dosing (FBI/CISA/EPA/MS-ISAC Advisory AA21-042A), and subsequent joint advisories documented further intrusions at US water utilities (AA21-287A). In leak-detection benchmarks such as BATADAL (Taormina et al., 2018), rule-checking and model-based validation proved effective at exposing manipulated SCADA telemetry.

Without an ingestion security layer, an attacker who injects forged, replayed, or frozen pressure readings into AquaGrid could either **mask a real underground burst** (evasion) or **flood utility operators with false leak dispatches** (denial of operational trust).

---

## 2. System Trust Boundaries & Assets

```
[External / Untrusted Edge]            [Trust Boundary 1: Ingestion]        [Internal Services]
SCADA Gateway / 2019 Replayer  ──HTTP──►  Ingestion Service + Security  ──MQ──► Detection Service
(HMAC-signed JSON envelopes)              Layer (Auth, Bounds, Spoof)           (Graph Residuals + Dijkstra)
                                                │                                      │
                                                ▼ (Audit Logs)                         ▼ (Alerts + Routes)
                                           PostgreSQL  ◄────────────── Alerting & API Service ──WS──► Next.js Dashboard
```

**Primary Assets:**
1. **SCADA Pressure Telemetry Stream** (33 L-Town sensors, 5-minute cadence).
2. **HMAC Shared Secret (`SCADA_HMAC_SECRET`)** and authorized gateway allowlist.
3. **Detection State** (per-sensor rolling calibration & spoof-detection history).
4. **Leak Alerts, Dispatch Routes & Security Audit Logs** stored in PostgreSQL.
5. **Nominal Hydraulic Model (`L-TOWN.inp`)** and cached baselines (isolated from `L-TOWN_Real.inp`).

---

## 3. STRIDE Analysis & Mitigations

| STRIDE Category | Target Component | Concrete Threat Scenario | AquaGrid Mitigation | Implementation Scope & Verification |
| :--- | :--- | :--- | :--- | :--- |
| **S — Spoofing** | SCADA Gateway → Ingestion Service | A rogue host impersonates a municipal pressure gateway and injects fabricated low-pressure readings to trigger fake crew dispatches, or replays an old healthy frame to mask a real leak. | Mandatory **HMAC-SHA256** authentication verified with constant-time `hmac.compare_digest`, explicit **gateway allowlist** (`ALLOWED_GATEWAY_IDS`), wire timestamp freshness window (`HMAC_MAX_SKEW_SECONDS`), and bounded **TTL nonce cache** (`NONCE_TTL_SECONDS`). | **Phase 3b** (`src/security/auth.py`), enforced in **Phase 4a** Ingestion API. Verified by `test_unauthorized_gateway_is_rejected_even_with_valid_secret`, `test_replayed_nonce_is_rejected_within_ttl`, and `test_stale_and_future_timestamps_outside_skew_window_are_rejected`. |
| **T — Tampering** | Telemetry in transit / compromised sensor payload | An attacker modifies pressure values in flight, injects `NaN`/`Inf` or negative pressures (`-12.5 m`) to crash or corrupt residuals, or freezes a compromised sensor to hide an active pipe burst. | **Canonical JSON HMAC** rejects any post-signing modification (`INVALID_HMAC`). **Finite-float guard** + **Pydantic `extra="forbid"`** + **physical pressure bounds** (`0–120 m`) + **stateful spike (`>15 m/step`) & flat-line freeze checks** reject or flag manipulated readings **without** updating trusted sensor history (preventing history poisoning). | **Phase 3b** (`src/security/validator.py`). Verified by `test_tampered_payload_fails_hmac_verification`, `test_out_of_range_physical_pressure_is_rejected`, `test_impossible_pressure_spike_is_flagged_without_poisoning_history`, and `test_flatline_frozen_sensor_is_flagged_as_spoof_after_window`. |
| **R — Repudiation** | Ingestion Service & Alerting API | A compromised gateway or operator disputes whether a suspicious packet was ever sent or rejected. | Every evaluated envelope emits an immutable structured **`SecurityVerdict`** recording `gateway_id`, `nonce`, `reading_timestamp`, `sent_at_utc`, `evaluated_at_utc`, `status`, and exact `ViolationCode`s, persisted to PostgreSQL `security_audit_logs`. | Verdict schema built in **Phase 3b** (`src/security/schemas.py`); persisted to PostgreSQL in **Phase 4a** and surfaced in **Phase 5b** Security Audit Log UI. |
| **I — Information Disclosure** | `.env`, Git repo, API error responses | Accidental commit of HMAC secrets, database credentials, or hidden benchmark data (`L-TOWN_Real.inp`); leaking expected HMAC digests in error messages. | `.env` and `data/` are excluded via `.gitignore`; `src/config.py` loads secrets exclusively from environment variables; `HmacReplayAuthenticator` never echoes the expected HMAC digest in failure messages; `ensure_not_forbidden_model()` blocks `L-TOWN_Real.inp`. | **Phase 1a + 3b** (`.gitignore`, `src/config.py`, `src/security/auth.py`). Verified by `test_settings_reject_real_model_data_leakage` and `test_tampered_payload_fails_hmac_verification`. |
| **D — Denial of Service** | Ingestion Service & Nonce Cache | An unauthenticated attacker floods random nonces to exhaust RAM or evict valid nonces, or overwhelms Detection Service with unvalidated traffic. | **HMAC is verified BEFORE recording any nonce**, so unauthenticated floods never enter `_seen_nonces`; the nonce cache is strictly **bounded** (`NONCE_MAX_CACHE_SIZE`) with TTL eviction; RabbitMQ decouples ingestion bursts from detection workers. | **Phase 3b** (`HmacReplayAuthenticator`) + **Phase 4a/4b** (RabbitMQ decoupling). |
| **E — Elevation of Privilege** | Ingestion / Detection / Dashboard Services | An attacker leverages a telemetry ingestion endpoint to inject arbitrary sensor IDs, alter configuration, or reach internal broker/DB directly. | Strict schema (`extra="forbid"`), **sensor-ID allowlist** (only L-Town's 33 registered pressure nodes accepted), container network isolation in Docker Compose (RabbitMQ & PostgreSQL not exposed as unauthenticated public APIs), and read-only separation of ground-truth data. | **Phase 3b** (`UNKNOWN_SENSOR` rejection) + **Phase 4a/4b** (Docker Compose service isolation). Verified by `test_unknown_sensor_missing_sensor_and_nan_values_are_rejected`. |

---

## 4. Residual Risks & Production Hardening (Outside Student-Prototype Scope)

For a real municipal deployment (e.g., BWSSB or DJB), the following production infrastructure controls would be layered on top of AquaGrid's application security:
- **Transport Encryption (mTLS):** Terminate TLS 1.3 with mutual client certificates between field RTUs/gateways and the Ingestion Service.
- **Secret Management & Rotation:** Store per-gateway HMAC keys in a secrets manager (Vault / KMS) with automated key rotation rather than a single shared `.env` secret.
- **Network Rate Limiting & WAF:** Place an API gateway with per-IP rate limiting in front of Ingestion and Alerting endpoints.
- **Role-Based Access Control (RBAC):** Add OIDC/SSO operator authentication for acknowledging alerts and modifying thresholds on the dashboard.
