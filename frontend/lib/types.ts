export type MapLayer = "evidence" | "residual" | "pressure";
export type DashboardTab = "overview" | "live" | "scorecard" | "security" | "simulation";

export interface NetworkNode {
  id: string;
  x: number;
  y: number;
  node_type: "junction" | "reservoir" | "tank" | string;
  elevation_m: number;
  is_sensor: boolean;
  is_depot: boolean;
}

export interface NetworkEdge {
  link_id: string;
  u: string;
  v: string;
  length_m: number;
  link_type: "pipe" | "pump" | "valve" | string;
}

export interface NetworkBounds {
  min_x: number;
  max_x: number;
  min_y: number;
  max_y: number;
}

export interface NetworkTopology {
  inp_file: string;
  depot_node_id: string;
  num_nodes: number;
  num_edges: number;
  num_sensors: number;
  total_pipe_length_km: number;
  bounds: NetworkBounds;
  nodes: NetworkNode[];
  edges: NetworkEdge[];
}

export interface SuspectPipe {
  link_id: string;
  score: number;
}

export interface LiveFrame {
  reading_timestamp: string;
  processed_at_utc: string;
  is_warm: boolean;
  alpha: number;
  max_score: number;
  top_link_id: string;
  alert_triggered: boolean;
  top_suspects: SuspectPipe[];
  sensor_pressures: Record<string, number>;
  sensor_residuals: Record<string, number>;
  node_residuals: number[];
  node_pressures: number[];
}

export interface DispatchRoute {
  depot_node_id: string;
  target_link_id: string | null;
  target_endpoints: [string, string] | null;
  arrival_node_id: string;
  node_path: string[];
  edge_path: string[];
  coordinates: [number, number][];
  target_midpoint_xy: [number, number];
  hop_count: number;
  distance_to_endpoint_m: number;
  pipe_length_m: number;
  total_distance_m: number;
  crew_speed_kmh: number;
  estimated_travel_minutes: number;
}

export interface LeakAlert {
  id: number;
  detected_at_utc: string;
  reading_timestamp: string;
  detector_name: string;
  flagged_link_id: string;
  score: number;
  route: DispatchRoute;
  acknowledged: boolean;
}

export interface AlertSummary {
  total: number;
  unacknowledged: number;
  acknowledged: number;
}

export interface AlertsResponse {
  count: number;
  summary: AlertSummary;
  alerts: LeakAlert[];
}

export interface ServiceHealthMap {
  ingestion: boolean;
  detection: boolean;
  alerting: boolean;
}

export interface BenchmarkMetricsRow {
  alpha?: number;
  total_events: number;
  tp: number;
  fp: number;
  fn: number;
  precision: number;
  recall_tpr: number;
  f1_score: number;
  median_delay_h: number | null;
  new_year_tp: number;
  new_year_total: number;
  new_year_recall: number;
}

export interface MatchedLeakRecord {
  true_link_id: string;
  leak_type: string;
  started_in_eval_year: boolean;
  leak_start_time: string;
  leak_end_time: string;
  alarm_time: string;
  flagged_link_id: string;
  distance_m: number;
  delay_from_leak_start_hours: number;
  delay_in_eval_year_hours: number;
  alarm_score: number;
}

export interface MissedLeakRecord {
  true_link_id: string;
  leak_type: string;
  started_in_eval_year: boolean;
  leak_start_time: string;
  leak_end_time: string;
}

export interface EvaluationReport {
  protocol: string;
  config: {
    adaptive_short_window_hours: number;
    adaptive_baseline_window_hours: number;
    alarm_persistence_steps: number;
    alarm_cooldown_hours: number;
    battledim_max_distance_m: number;
    alpha_grid: number[];
  };
  validation_2018_selection: {
    adaptive_edge_residual: {
      selected_alpha: number;
      best_2018_metrics: BenchmarkMetricsRow;
      sweep: BenchmarkMetricsRow[];
    };
    adaptive_hotelling_t2: {
      selected_alpha: number;
      best_2018_metrics: BenchmarkMetricsRow;
      sweep: BenchmarkMetricsRow[];
    };
  };
  benchmark_2019_comparison: {
    static_edge_residual_part2a: BenchmarkMetricsRow;
    adaptive_edge_residual: BenchmarkMetricsRow;
    adaptive_hotelling_t2: BenchmarkMetricsRow;
  };
  detailed_2019_adaptive_edge_residual: {
    matched_leaks: MatchedLeakRecord[];
    missed_leaks: MissedLeakRecord[];
  };
  elapsed_seconds: number;
}

export interface SecurityViolationDetail {
  code: string;
  message: string;
  sensor_id: string | null;
  observed_value: number | null;
}

export interface SecurityAuditLog {
  id: number;
  evaluated_at_utc: string;
  reading_timestamp: string;
  sent_at_utc: string;
  gateway_id: string;
  nonce: string;
  status: "ACCEPTED" | "REJECTED" | "FLAGGED_SPOOF" | string;
  violation_codes: string[];
  details: SecurityViolationDetail[];
}

export interface SecurityAuditSummary {
  total: number;
  status_counts: Record<string, number>;
  violation_counts: Record<string, number>;
}

export interface TamperScenarioInfo {
  id: string;
  stride: string;
  expected_status: string;
}

export interface TamperDemoResponse {
  scenario: string;
  target_sensor_id: string;
  audit_id: number;
  queued: boolean;
  verdict: {
    status: string;
    gateway_id: string;
    nonce: string;
    reading_timestamp: string;
    sent_at_utc: string;
    evaluated_at_utc: string;
    violations: SecurityViolationDetail[];
  };
}

export type WsEvent =
  | {
      type: "connected";
      data: {
        frames_received: number;
        alerts_received: number;
        latest_frame: LiveFrame | null;
      };
    }
  | { type: "telemetry_frame"; data: LiveFrame }
  | { type: "leak_alert"; data: LeakAlert }
  | { type: "alert_acknowledged"; data: LeakAlert };

export interface ObservabilityReport {
  total_sensors: number;
  active_sensor_count: number;
  dropped_sensor_count: number;
  active_sensors: string[];
  dropped_sensors: string[];
  baseline_observable_edge_count: number;
  observable_edge_count: number;
  newly_blind_edge_count: number;
  newly_blind_link_ids: string[];
  observability_ratio: number;
  degraded_mode: boolean;
}

export interface ValveIsolationPlan {
  target_link_id: string;
  target_endpoints: [string, string];
  target_pipe_length_m: number;
  shutoff_junctions: string[];
  nearby_network_valves: string[];
  closed_adjacent_link_ids: string[];
  is_hydraulic_bridge: boolean;
  bridge_downstream_junction_count: number;
  affected_junction_ids: string[];
  affected_junction_count: number;
  isolated_pipe_length_m: number;
  percent_network_affected: number;
}

export interface NRWLossEstimate {
  pressure_head_m: number;
  leak_diameter_mm: number;
  discharge_coeff: number;
  elapsed_hours: number;
  tariff_inr_per_m3: number;
  flow_rate_m3_per_hr: number;
  flow_rate_l_per_min: number;
  estimated_volume_lost_m3: number;
  estimated_volume_lost_liters: number;
  estimated_cost_per_hr_inr: number;
  estimated_total_cost_inr: number;
}

export interface LeakImpactResponse {
  link_id: string;
  pressure_source: "live_frame" | "user_param" | "nominal_default";
  isolation: ValveIsolationPlan;
  nrw_loss: NRWLossEstimate;
}

export interface BurstScenario {
  true_link_id: string;
  flagged_link_id: string;
  leak_type: string;
  leak_start_time: string;
  started_in_eval_year: boolean;
  distance_m: number;
  delay_in_eval_year_hours: number;
  start_step: number;
  recommended_limit: number;
}

export interface BurstCatalogResponse {
  count: number;
  scenarios: BurstScenario[];
}

export interface WhatIfRequest {
  link_id: string;
  leak_diameter_mm: number;
  duration_hours: number;
  leak_onset_hour: number;
  tariff_inr_per_m3: number;
  stream_to_pipeline: boolean;
}

export interface WhatIfAffectedSensor {
  sensor_id: string;
  peak_pressure_drop_m: number;
  min_pressure_m: number;
}

export interface WhatIfSummary {
  link_id: string;
  leak_diameter_mm: number;
  duration_hours: number;
  leak_onset_hour: number;
  tariff_inr_per_m3: number;
  peak_leak_rate_l_per_min: number;
  total_leak_volume_m3: number;
  estimated_cost_inr: number;
  top_affected_sensors: WhatIfAffectedSensor[];
  frame_count: number;
  streamed_to_pipeline: boolean;
  frames_streamed: number;
}
