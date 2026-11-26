"""Centralized configuration for AquaGrid loaded strictly from .env / environment variables."""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from typing import Literal
from urllib.parse import quote_plus

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def parse_csv_patterns(raw: str) -> list[str]:
    """Parse a comma-separated pattern string into clean lowercase tokens."""
    patterns = [token.strip().lower() for token in raw.split(",") if token.strip()]
    if not patterns:
        raise ValueError("FORBIDDEN_MODEL_PATTERNS must contain at least one non-empty pattern.")
    return patterns


def parse_csv_tokens(raw: str, field_name: str) -> list[str]:
    """Parse a comma-separated string into non-empty stripped tokens preserving case."""
    tokens = [token.strip() for token in raw.split(",") if token.strip()]
    if not tokens:
        raise ValueError(f"{field_name} must contain at least one non-empty entry.")
    return tokens


def parse_optional_csv_tokens(raw: str) -> list[str]:
    """Parse a possibly empty comma-separated string into stripped tokens."""
    return [token.strip() for token in raw.split(",") if token.strip()]


def parse_float_grid(raw: str) -> list[float]:
    """Parse a comma-separated string of positive floats for hyperparameter validation grids."""
    values: list[float] = []
    for token in raw.split(","):
        cleaned = token.strip()
        if not cleaned:
            continue
        val = float(cleaned)
        if val <= 0.0:
            raise ValueError(f"Grid values must be > 0, got {val}")
        values.append(val)
    if not values:
        raise ValueError("EVAL_ALPHA_GRID must contain at least one positive float.")
    return values


def ensure_not_forbidden_model(
    path_or_name: str | Path,
    forbidden_patterns: Sequence[str],
) -> None:
    """Reject any EPANET model matching configured anti-data-leakage patterns."""
    cleaned = [p.strip().lower() for p in forbidden_patterns if p.strip()]
    if not cleaned:
        raise ValueError("forbidden_patterns must not be empty.")

    filename = Path(path_or_name).name.lower()
    stem = Path(filename).stem
    for pattern in cleaned:
        if pattern == filename or pattern in stem:
            raise ValueError(
                f"Refusing to load forbidden model '{filename}' (matched pattern '{pattern}'). "
                "AquaGrid must only load the nominal network model to prevent data leakage."
            )


class Settings(BaseSettings):
    """Runtime settings with zero hardcoded file paths, credentials or magic parameters."""

    model_config = SettingsConfigDict(
        env_file=PROJECT_ROOT / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    data_raw_dir: Path
    data_processed_dir: Path

    epanet_inp_file: str
    forbidden_model_patterns: str

    dataset_config_file: str
    readme_file: str
    fixed_leakages_report_file: str
    pressures_2018_file: str
    pressures_2019_file: str
    flows_2018_file: str
    flows_2019_file: str
    levels_2018_file: str
    levels_2019_file: str
    demands_2018_file: str
    demands_2019_file: str
    leakages_2018_file: str
    leakages_2019_file: str

    wntr_sanity_check_hours: int = Field(gt=0)
    min_non_pipe_link_length_m: float = Field(gt=0.0)
    audit_preview_lines: int = Field(gt=0)
    csv_dialect_max_scan_lines: int = Field(gt=0)
    csv_dialect_min_decimal_hits: int = Field(gt=0)

    parquet_compression: str
    timestep_minutes: int = Field(gt=0)
    baseline_sim_weeks: int = Field(ge=2)
    baseline_weekly_file: str
    baseline_metadata_file: str
    leak_events_parquet_file: str

    expected_steps_per_year: int = Field(gt=0)
    expected_junctions: int = Field(gt=0)
    expected_pipes: int = Field(gt=0)
    expected_pressure_sensors: int = Field(gt=0)

    # Phase 2a Static Detection & Calibration
    calibration_profile_period: Literal["daily", "weekly"]
    detection_window_hours: int = Field(gt=0)
    edge_threshold_alpha: float = Field(gt=0.0)
    t2_threshold_alpha: float = Field(gt=0.0)
    t2_cov_ridge: float = Field(gt=0.0)
    alarm_persistence_steps: int = Field(ge=1)
    alarm_merge_gap_steps: int = Field(ge=1)
    min_edge_mad_m: float = Field(gt=0.0)
    laplacian_operator_norm_eps: float = Field(gt=0.0)
    detections_edge_file: str
    detections_t2_file: str
    phase2a_diagnostics_file: str

    # Phase 2b Adaptive Change Detection & BattLeDIM Evaluation
    adaptive_short_window_hours: int = Field(gt=0)
    adaptive_baseline_window_hours: int = Field(gt=0)
    alarm_cooldown_hours: int = Field(gt=0)
    battledim_max_distance_m: float = Field(gt=0.0)
    eval_alpha_grid: str
    eval_report_2019_file: str
    adaptive_edge_events_2019_file: str
    adaptive_t2_events_2019_file: str

    # Phase 3a Repair-Dispatch Routing
    repair_depot_node_id: str = Field(min_length=1)
    repair_crew_speed_kmh: float = Field(gt=0.0)
    dispatch_routes_2019_file: str

    # Phase 3b Ingestion Security Layer & Spoof Detection
    scada_hmac_secret: str = Field(min_length=16)
    allowed_gateway_ids: str
    hmac_max_skew_seconds: int = Field(gt=0)
    nonce_ttl_seconds: int = Field(gt=0)
    nonce_max_cache_size: int = Field(ge=10)
    pressure_min_valid_m: float
    pressure_max_valid_m: float
    max_pressure_step_m: float = Field(gt=0.0)
    flatline_window_steps: int = Field(ge=2)
    flatline_tolerance_m: float = Field(ge=0.0)
    flatline_exempt_sensor_ids: str = ""
    security_audit_sample_steps: int = Field(ge=1)
    phase3b_security_report_file: str

    # Phase 4a PostgreSQL, RabbitMQ, Ingestion Service & Replayer
    postgres_host: str = Field(min_length=1)
    postgres_port: int = Field(ge=1, le=65535)
    postgres_db: str = Field(min_length=1)
    postgres_user: str = Field(min_length=1)
    postgres_password: str = Field(min_length=1)

    rabbitmq_host: str = Field(min_length=1)
    rabbitmq_port: int = Field(ge=1, le=65535)
    rabbitmq_mgmt_port: int = Field(ge=1, le=65535)
    rabbitmq_user: str = Field(min_length=1)
    rabbitmq_password: str = Field(min_length=1)
    rabbitmq_telemetry_queue: str = Field(min_length=1)
    rabbitmq_alerts_queue: str = Field(min_length=1)
    rabbitmq_live_frames_queue: str = Field(min_length=1)

    ingestion_host: str = Field(min_length=1)
    ingestion_port: int = Field(ge=1, le=65535)
    ingestion_base_url: str = Field(min_length=1)
    cors_origins: str

    replayer_gateway_id: str = Field(min_length=1)
    replayer_tick_delay_sec: float = Field(ge=0.0)
    replayer_default_limit: int = Field(ge=1)

    # Phase 4b Detection Microservice, Alerting & Dashboard API & Burst Demo
    detection_host: str = Field(min_length=1)
    detection_port: int = Field(ge=1, le=65535)
    detection_base_url: str = Field(min_length=1)
    alerting_host: str = Field(min_length=1)
    alerting_port: int = Field(ge=1, le=65535)
    alerting_base_url: str = Field(min_length=1)
    live_detection_alpha: float = Field(gt=0.0)
    live_warm_start_enabled: bool
    burst_demo_start_step: int = Field(ge=0)
    burst_demo_steps: int = Field(ge=1)
    burst_demo_tick_delay_sec: float = Field(ge=0.0)

    @property
    def forbidden_patterns_list(self) -> list[str]:
        return parse_csv_patterns(self.forbidden_model_patterns)

    @property
    def eval_alpha_grid_list(self) -> list[float]:
        return parse_float_grid(self.eval_alpha_grid)

    @property
    def allowed_gateway_ids_list(self) -> list[str]:
        return parse_csv_tokens(self.allowed_gateway_ids, "ALLOWED_GATEWAY_IDS")

    @property
    def flatline_exempt_sensor_ids_list(self) -> list[str]:
        return parse_optional_csv_tokens(self.flatline_exempt_sensor_ids)

    @property
    def cors_origins_list(self) -> list[str]:
        return parse_csv_tokens(self.cors_origins, "CORS_ORIGINS")

    @property
    def postgres_dsn(self) -> str:
        user = quote_plus(self.postgres_user)
        pwd = quote_plus(self.postgres_password)
        return f"postgresql://{user}:{pwd}@{self.postgres_host}:{self.postgres_port}/{self.postgres_db}"

    @property
    def rabbitmq_url(self) -> str:
        user = quote_plus(self.rabbitmq_user)
        pwd = quote_plus(self.rabbitmq_password)
        return f"amqp://{user}:{pwd}@{self.rabbitmq_host}:{self.rabbitmq_port}/"

    @model_validator(mode="after")
    def _validate_cross_fields(self) -> Settings:
        ensure_not_forbidden_model(self.epanet_inp_file, self.forbidden_patterns_list)
        if self.pressure_max_valid_m <= self.pressure_min_valid_m:
            raise ValueError(
                f"PRESSURE_MAX_VALID_M ({self.pressure_max_valid_m}) must be greater than "
                f"PRESSURE_MIN_VALID_M ({self.pressure_min_valid_m})."
            )
        if self.nonce_ttl_seconds < self.hmac_max_skew_seconds:
            raise ValueError(
                f"NONCE_TTL_SECONDS ({self.nonce_ttl_seconds}) must be >= "
                f"HMAC_MAX_SKEW_SECONDS ({self.hmac_max_skew_seconds}) to prevent replay gaps."
            )
        return self

    def _resolve_dir(self, path: Path) -> Path:
        return path if path.is_absolute() else (PROJECT_ROOT / path).resolve()

    def _hours_to_steps(self, hours: int, label: str) -> int:
        minutes = hours * 60
        if minutes % self.timestep_minutes != 0:
            raise ValueError(
                f"{label} ({hours}h) must be divisible by timestep_minutes ({self.timestep_minutes}m)"
            )
        return minutes // self.timestep_minutes

    @property
    def raw_dir_path(self) -> Path:
        return self._resolve_dir(self.data_raw_dir)

    @property
    def processed_dir_path(self) -> Path:
        return self._resolve_dir(self.data_processed_dir)

    @property
    def epanet_inp_path(self) -> Path:
        return self.raw_dir_path / self.epanet_inp_file

    @property
    def dataset_config_path(self) -> Path:
        return self.raw_dir_path / self.dataset_config_file

    @property
    def readme_path(self) -> Path:
        return self.raw_dir_path / self.readme_file

    @property
    def fixed_leakages_report_path(self) -> Path:
        return self.raw_dir_path / self.fixed_leakages_report_file

    @property
    def pressures_2018_path(self) -> Path:
        return self.raw_dir_path / self.pressures_2018_file

    @property
    def pressures_2019_path(self) -> Path:
        return self.raw_dir_path / self.pressures_2019_file

    @property
    def flows_2018_path(self) -> Path:
        return self.raw_dir_path / self.flows_2018_file

    @property
    def flows_2019_path(self) -> Path:
        return self.raw_dir_path / self.flows_2019_file

    @property
    def levels_2018_path(self) -> Path:
        return self.raw_dir_path / self.levels_2018_file

    @property
    def levels_2019_path(self) -> Path:
        return self.raw_dir_path / self.levels_2019_file

    @property
    def demands_2018_path(self) -> Path:
        return self.raw_dir_path / self.demands_2018_file

    @property
    def demands_2019_path(self) -> Path:
        return self.raw_dir_path / self.demands_2019_file

    @property
    def leakages_2018_path(self) -> Path:
        return self.raw_dir_path / self.leakages_2018_file

    @property
    def leakages_2019_path(self) -> Path:
        return self.raw_dir_path / self.leakages_2019_file

    @property
    def baseline_weekly_path(self) -> Path:
        return self.processed_dir_path / self.baseline_weekly_file

    @property
    def baseline_metadata_path(self) -> Path:
        return self.processed_dir_path / self.baseline_metadata_file

    @property
    def leak_events_parquet_path(self) -> Path:
        return self.processed_dir_path / self.leak_events_parquet_file

    @property
    def detections_edge_path(self) -> Path:
        return self.processed_dir_path / self.detections_edge_file

    @property
    def detections_t2_path(self) -> Path:
        return self.processed_dir_path / self.detections_t2_file

    @property
    def phase2a_diagnostics_path(self) -> Path:
        return self.processed_dir_path / self.phase2a_diagnostics_file

    @property
    def eval_report_2019_path(self) -> Path:
        return self.processed_dir_path / self.eval_report_2019_file

    @property
    def adaptive_edge_events_2019_path(self) -> Path:
        return self.processed_dir_path / self.adaptive_edge_events_2019_file

    @property
    def adaptive_t2_events_2019_path(self) -> Path:
        return self.processed_dir_path / self.adaptive_t2_events_2019_file

    @property
    def dispatch_routes_2019_path(self) -> Path:
        return self.processed_dir_path / self.dispatch_routes_2019_file

    @property
    def phase3b_security_report_path(self) -> Path:
        return self.processed_dir_path / self.phase3b_security_report_file

    @property
    def steps_per_day(self) -> int:
        if 1440 % self.timestep_minutes != 0:
            raise ValueError(f"1440 must be divisible by timestep_minutes={self.timestep_minutes}")
        return 1440 // self.timestep_minutes

    @property
    def steps_per_week(self) -> int:
        return self.steps_per_day * 7

    @property
    def detection_window_steps(self) -> int:
        return self._hours_to_steps(self.detection_window_hours, "detection_window_hours")

    @property
    def adaptive_short_window_steps(self) -> int:
        return self._hours_to_steps(self.adaptive_short_window_hours, "adaptive_short_window_hours")

    @property
    def adaptive_baseline_window_steps(self) -> int:
        return self._hours_to_steps(
            self.adaptive_baseline_window_hours, "adaptive_baseline_window_hours"
        )

    @property
    def alarm_cooldown_steps(self) -> int:
        return self._hours_to_steps(self.alarm_cooldown_hours, "alarm_cooldown_hours")


def get_settings() -> Settings:
    """Return a fresh Settings instance loaded from .env and environment variables."""
    return Settings()
