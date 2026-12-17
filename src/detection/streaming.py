"""Real-time frame-by-frame Adaptive Edge-Residual Detector + 785-node map state & Dijkstra routing."""

from __future__ import annotations

from collections import deque
from collections.abc import Callable, Iterable
from datetime import datetime, timezone
from typing import Any

import numpy as np
import pandas as pd

from src.config import Settings, get_settings
from src.data.graph_loader import load_network_graph
from src.data.hydraulic_baseline import expand_weekly_baseline, get_verified_day_offset
from src.detection.calibration import SensorResidualCalibrator, compute_raw_sensor_residuals
from src.detection.edge_residual import EdgeResidualDetector
from src.detection.laplacian import GraphHarmonicInterpolator
from src.evaluation.battledim_scorer import PipeDistanceLookup
from src.routing.dijkstra import RepairDispatchRouter


def _naive_utc_timestamp(ts: datetime | str | pd.Timestamp) -> pd.Timestamp:
    """Convert any timestamp string/datetime to a timezone-naive UTC pd.Timestamp for Parquet lookup."""
    stamp = pd.Timestamp(ts)
    if stamp.tzinfo is not None:
        stamp = stamp.tz_convert("UTC").tz_localize(None)
    return stamp


class StreamingEdgeDetector:
    """Streaming counterpart of Phase 2b's adaptive EdgeResidualDetector.

    Maintains a fixed ring buffer of calibrated 33-sensor residuals (length short + base),
    emits 785-node interpolated residuals & estimated pressures for Canvas map rendering,
    and attaches a real weighted Dijkstra repair route whenever a leak alarm fires.
    """

    def __init__(
        self,
        edge_detector: EdgeResidualDetector,
        calibrator: SensorResidualCalibrator,
        weekly_baseline: pd.DataFrame,
        day_offset_by_year: dict[int, int],
        timestep_minutes: int,
        pipe_distance_fn: Callable[[str, str], float],
        router: RepairDispatchRouter,
        cooldown_steps: int,
        cooldown_radius_m: float,
        alpha: float,
        historical_calibrated_df: pd.DataFrame | None = None,
        warm_start_enabled: bool = True,
        min_active_sensors: int = 25,
    ) -> None:
        if not edge_detector.is_fitted:
            raise RuntimeError("EdgeResidualDetector must be fitted before creating StreamingEdgeDetector.")
        if edge_detector.baseline_window_steps is None:
            raise ValueError("StreamingEdgeDetector requires an adaptive EdgeResidualDetector (baseline_window_steps set).")

        self.detector = edge_detector
        self.calibrator = calibrator
        self.weekly_baseline = weekly_baseline
        self.day_offset_by_year = dict(day_offset_by_year)
        self.timestep_minutes = int(timestep_minutes)
        self.pipe_distance_fn = pipe_distance_fn
        self.router = router
        self.cooldown_steps = int(cooldown_steps)
        self.cooldown_radius_m = float(cooldown_radius_m)
        self.alpha = float(alpha)
        self.historical_calibrated_df = historical_calibrated_df
        self.warm_start_enabled = bool(warm_start_enabled)
        self.min_active_sensors = int(min_active_sensors)
        self.quarantined_sensors: set[str] = set()

        self.interpolator = edge_detector.interpolator
        self.sensor_nodes = list(self.interpolator.sensor_nodes)
        self.node_ids = list(self.interpolator.node_ids)
        self.edge_ids = list(self.interpolator.edge_ids)
        self.short_steps = int(edge_detector.window_steps)
        self.base_steps = int(edge_detector.baseline_window_steps)
        self.buffer_capacity = self.short_steps + self.base_steps

        assert edge_detector._edge_median is not None
        assert edge_detector._edge_scale is not None
        assert edge_detector._active_edge_mask is not None
        self._edge_median = edge_detector._edge_median
        self._inv_scale = np.where(
            edge_detector._active_edge_mask,
            1.0 / np.where(edge_detector._active_edge_mask, edge_detector._edge_scale, 1.0),
            0.0,
        )

        # Pre-order weekly baseline columns to match sorted node_ids for fast 785-node pressure estimates
        self._baseline_all_nodes = weekly_baseline[self.node_ids]

        self._buffer: deque[np.ndarray] = deque(maxlen=self.buffer_capacity)
        self._run_counts: np.ndarray = np.zeros(self.interpolator.num_edges, dtype=np.int32)
        self._recent_alerts: list[tuple[int, str]] = []
        self._step_counter: int = 0
        self._last_reading_ts: pd.Timestamp | None = None
        self._frames_processed: int = 0
        self._alerts_emitted: int = 0
        self._last_max_score: float = 0.0
        self._last_top_link_id: str = ""

    @property
    def sensor_ids(self) -> list[str]:
        return self.sensor_nodes

    @classmethod
    def from_settings(cls, settings: Settings) -> StreamingEdgeDetector:
        """Build and fit StreamingEdgeDetector strictly on 2018 historical SCADA (zero 2019 label use)."""
        graph, _ = load_network_graph(
            settings.epanet_inp_path,
            min_non_pipe_length_m=settings.min_non_pipe_link_length_m,
            forbidden_patterns=settings.forbidden_patterns_list,
        )
        dist_lookup = PipeDistanceLookup(graph)
        router = RepairDispatchRouter(
            graph=graph,
            default_depot_node_id=settings.repair_depot_node_id,
            crew_speed_kmh=settings.repair_crew_speed_kmh,
        )

        weekly_baseline = pd.read_parquet(settings.baseline_weekly_path)
        p2018 = pd.read_parquet(settings.processed_dir_path / "scada_2018_pressures.parquet")
        p2019 = pd.read_parquet(settings.processed_dir_path / "scada_2019_pressures.parquet")

        offset_2018 = get_verified_day_offset(settings.baseline_metadata_path, 2018)
        offset_2019 = get_verified_day_offset(settings.baseline_metadata_path, 2019)

        raw_2018 = compute_raw_sensor_residuals(
            weekly_baseline, p2018, settings.timestep_minutes, offset_2018
        )
        calibrator = SensorResidualCalibrator(
            timestep_minutes=settings.timestep_minutes,
            profile_period=settings.calibration_profile_period,
        ).fit(raw_2018, day_offset=offset_2018)
        calib_2018 = calibrator.transform(raw_2018, day_offset=offset_2018)

        sensor_nodes = list(p2018.columns)
        interpolator = GraphHarmonicInterpolator(
            graph=graph,
            sensor_nodes=sensor_nodes,
            operator_norm_eps=settings.laplacian_operator_norm_eps,
        )
        edge_detector = EdgeResidualDetector(
            interpolator=interpolator,
            window_steps=settings.adaptive_short_window_steps,
            baseline_window_steps=settings.adaptive_baseline_window_steps,
            require_positive_drop=True,
            alpha=settings.live_detection_alpha,
            persistence_steps=settings.alarm_persistence_steps,
            min_edge_mad_m=settings.min_edge_mad_m,
        ).fit(calib_2018)

        hist_df: pd.DataFrame | None = None
        if settings.live_warm_start_enabled:
            raw_2019 = compute_raw_sensor_residuals(
                weekly_baseline, p2019, settings.timestep_minutes, offset_2019
            )
            calib_2019 = calibrator.transform(raw_2019, day_offset=offset_2019)
            buf_cap = settings.adaptive_short_window_steps + settings.adaptive_baseline_window_steps
            hist_df = pd.concat([calib_2018.iloc[-buf_cap:], calib_2019], axis=0)

        return cls(
            edge_detector=edge_detector,
            calibrator=calibrator,
            weekly_baseline=weekly_baseline,
            day_offset_by_year={2018: offset_2018, 2019: offset_2019},
            timestep_minutes=settings.timestep_minutes,
            pipe_distance_fn=dist_lookup.distance_m,
            router=router,
            cooldown_steps=settings.alarm_cooldown_steps,
            cooldown_radius_m=settings.battledim_max_distance_m,
            alpha=settings.live_detection_alpha,
            historical_calibrated_df=hist_df,
            warm_start_enabled=settings.live_warm_start_enabled,
            min_active_sensors=getattr(settings, "min_active_sensors", 25),
        )

    @classmethod
    def from_artifacts(cls, settings: Settings | None = None) -> StreamingEdgeDetector:
        return cls.from_settings(settings or get_settings())

    def quarantine_sensors(self, sensor_ids: Iterable[str]) -> dict[str, Any]:
        requested = self.quarantined_sensors | {str(s) for s in sensor_ids}
        report = self.interpolator.compute_observability_report(
            requested,
            min_sensors=self.min_active_sensors,
        )
        self.quarantined_sensors = set(requested)
        return report

    def restore_sensors(self, sensor_ids: Iterable[str] | None = None) -> dict[str, Any]:
        if sensor_ids is None:
            self.quarantined_sensors.clear()
        else:
            for sid in sensor_ids:
                self.quarantined_sensors.discard(str(sid))
        return self.interpolator.compute_observability_report(
            self.quarantined_sensors,
            min_sensors=self.min_active_sensors,
        )

    def reset(self) -> None:
        """Reset streaming state for a fresh live replay session."""
        self._buffer.clear()
        self._run_counts.fill(0)
        self._recent_alerts.clear()
        self._step_counter = 0
        self._last_reading_ts = None
        self._frames_processed = 0
        self._alerts_emitted = 0
        self._last_max_score = 0.0
        self._last_top_link_id = ""
        self.quarantined_sensors.clear()

    def status_snapshot(self) -> dict[str, Any]:
        return {
            "frames_processed": self._frames_processed,
            "alerts_emitted": self._alerts_emitted,
            "buffer_filled": len(self._buffer),
            "buffer_capacity": self.buffer_capacity,
            "is_warm": len(self._buffer) >= self.buffer_capacity,
            "alpha": self.alpha,
            "last_reading_timestamp": (
                self._last_reading_ts.isoformat() if self._last_reading_ts is not None else None
            ),
            "last_max_score": round(self._last_max_score, 4),
            "last_top_link_id": self._last_top_link_id,
            "quarantined_sensors": sorted(self.quarantined_sensors),
            "active_sensor_count": len(self.sensor_nodes) - len(self.quarantined_sensors),
            "degraded_mode": len(self.quarantined_sensors) > 0,
        }

    def _day_offset_for_year(self, year: int) -> int:
        if year in self.day_offset_by_year:
            return self.day_offset_by_year[year]
        return self.day_offset_by_year.get(2019, 0)

    def _maybe_warm_start(self, reading_ts_naive: pd.Timestamp) -> None:
        """If warm-start is enabled and stream starts or jumps non-contiguously, seed buffer from history."""
        if not self.warm_start_enabled or self.historical_calibrated_df is None:
            return

        expected_delta = pd.Timedelta(minutes=self.timestep_minutes)
        is_contiguous = (
            self._last_reading_ts is not None
            and (reading_ts_naive - self._last_reading_ts) == expected_delta
        )
        if is_contiguous:
            return

        idx = self.historical_calibrated_df.index
        pos = int(idx.searchsorted(reading_ts_naive, side="left"))
        need = self.buffer_capacity - 1
        if pos <= 0:
            return

        start = max(0, pos - need)
        slice_arr = self.historical_calibrated_df.iloc[start:pos][self.sensor_nodes].to_numpy(
            dtype=np.float64
        )
        self._buffer.clear()
        self._run_counts.fill(0)
        self._recent_alerts.clear()
        for row in slice_arr:
            self._buffer.append(row)

    def process_frame(
        self,
        reading_timestamp: datetime | str | pd.Timestamp,
        pressures: dict[str, float] | None = None,
        *,
        sensor_pressures: dict[str, float] | None = None,
        quarantined_sensors: Iterable[str] | None = None,
    ) -> dict[str, Any]:
        """Process one telemetry frame and return live frame + any emitted alerts."""
        if pressures is None and sensor_pressures is not None:
            pressures = sensor_pressures
        if pressures is None:
            raise ValueError("pressures must be provided.")

        effective_quarantined = self.quarantined_sensors | {
            str(s) for s in (quarantined_sensors or ())
        }

        # Case A: Strict full-sensor mode (zero quarantine)
        if not effective_quarantined:
            missing = [s for s in self.sensor_nodes if s not in pressures]
            if missing:
                raise ValueError(f"Incoming telemetry frame missing required sensors: {missing[:5]}")
            for s in self.sensor_nodes:
                val = pressures[s]
                if not np.isfinite(float(val)):
                    raise ValueError(f"Non-finite sensor reading for '{s}': {val}")

            ts_naive = _naive_utc_timestamp(reading_timestamp)
            if pd.isna(ts_naive):
                raise ValueError(f"Invalid reading_timestamp: {reading_timestamp!r}")

            self._maybe_warm_start(ts_naive)

            offset = self._day_offset_for_year(int(ts_naive.year))
            ts_idx = pd.DatetimeIndex([ts_naive])

            expected_all = expand_weekly_baseline(
                weekly_baseline=self._baseline_all_nodes,
                timestamps=ts_idx,
                timestep_minutes=self.timestep_minutes,
                day_offset=offset,
            )
            expected_all_vec = expected_all.iloc[0].to_numpy(dtype=np.float64)
            expected_sensors_vec = expected_all[self.sensor_nodes].iloc[0].to_numpy(dtype=np.float64)
            obs_vec = np.array([float(pressures[s]) for s in self.sensor_nodes], dtype=np.float64)

            raw_res_vec = expected_sensors_vec - obs_vec
            raw_df = pd.DataFrame([raw_res_vec], index=ts_idx, columns=self.sensor_nodes)
            calib_vec = self.calibrator.transform(raw_df, day_offset=offset).iloc[0].to_numpy(
                dtype=np.float64
            )

            self._buffer.append(calib_vec)
            self._step_counter += 1
            self._frames_processed += 1
            self._last_reading_ts = ts_naive

            is_warm = len(self._buffer) >= self.buffer_capacity
            max_score = 0.0
            top_link_id = ""
            top_suspects: list[dict[str, Any]] = []
            emitted_alerts: list[dict[str, Any]] = []

            if is_warm:
                buf_arr = np.asarray(self._buffer, dtype=np.float64)
                base_mean = np.mean(buf_arr[: self.base_steps], axis=0)
                short_mean = np.mean(buf_arr[self.base_steps :], axis=0)
                delta_s = short_mean - base_mean

                e_vec = self.interpolator.edge_operator @ delta_s
                z_vec = np.abs(e_vec - self._edge_median) * self._inv_scale
                if self.detector.require_positive_drop:
                    mid_drop = self.interpolator.edge_midpoint_operator @ delta_s
                    z_vec = np.where(mid_drop > 0.0, z_vec, 0.0)

                top5_idx = np.argsort(-z_vec)[:5]
                for idx_np in top5_idx:
                    i = int(idx_np)
                    if z_vec[i] > 0.0:
                        top_suspects.append(
                            {"link_id": self.edge_ids[i], "score": round(float(z_vec[i]), 4)}
                        )

                best_idx = int(top5_idx[0])
                max_score = float(z_vec[best_idx])
                top_link_id = self.edge_ids[best_idx] if max_score > 0.0 else ""

                exceed = z_vec > self.alpha
                if not np.any(exceed):
                    self._run_counts.fill(0)
                else:
                    self._run_counts = np.where(exceed, self._run_counts + 1, 0)
                    ready = np.flatnonzero(self._run_counts >= self.detector.persistence_steps)
                    if ready.size > 0:
                        self._recent_alerts = [
                            (t_prev, link_prev)
                            for t_prev, link_prev in self._recent_alerts
                            if (self._step_counter - t_prev) < self.cooldown_steps
                        ]
                        ordered = ready[np.argsort(-z_vec[ready])]
                        detected_now = datetime.now(timezone.utc).isoformat()
                        for e_idx_np in ordered:
                            cand_link = self.edge_ids[int(e_idx_np)]
                            suppressed = any(
                                self.pipe_distance_fn(cand_link, prev_link) <= self.cooldown_radius_m
                                for _, prev_link in self._recent_alerts
                            )
                            if not suppressed:
                                route = self.router.route_to_link(cand_link)
                                alert_payload = {
                                    "detected_at_utc": detected_now,
                                    "reading_timestamp": ts_naive.tz_localize("UTC").isoformat(),
                                    "detector_name": "adaptive_edge_residual",
                                    "flagged_link_id": cand_link,
                                    "score": round(float(z_vec[int(e_idx_np)]), 4),
                                    "route": route.to_dict(),
                                }
                                emitted_alerts.append(alert_payload)
                                self._recent_alerts.append((self._step_counter, cand_link))
                                self._alerts_emitted += 1

                node_residuals = self.interpolator.reconstruct_nodes(delta_s)
            else:
                node_residuals = self.interpolator.reconstruct_nodes(calib_vec)

            est_node_pressures = expected_all_vec - self.interpolator.reconstruct_nodes(raw_res_vec)

            self._last_max_score = max_score
            self._last_top_link_id = top_link_id

            live_frame = {
                "reading_timestamp": ts_naive.tz_localize("UTC").isoformat(),
                "processed_at_utc": datetime.now(timezone.utc).isoformat(),
                "is_warm": is_warm,
                "alpha": self.alpha,
                "max_score": round(max_score, 4),
                "top_link_id": top_link_id,
                "alert_triggered": len(emitted_alerts) > 0,
                "top_suspects": top_suspects,
                "sensor_pressures": {s: round(float(pressures[s]), 3) for s in self.sensor_nodes},
                "sensor_residuals": {
                    s: round(float(calib_vec[i]), 4) for i, s in enumerate(self.sensor_nodes)
                },
                "node_residuals": [round(float(v), 4) for v in node_residuals.tolist()],
                "node_pressures": [round(float(v), 2) for v in est_node_pressures.tolist()],
                "degraded_mode": False,
                "active_sensor_count": len(self.sensor_nodes),
                "quarantined_sensors": [],
                "observability_ratio": 1.0,
            }
            res = dict(live_frame)
            res["frame"] = live_frame
            res["alerts"] = emitted_alerts
            return res

        # Case B: Degraded mode with quarantined sensors
        unknown_q = [s for s in effective_quarantined if s not in self.sensor_nodes]
        if unknown_q:
            raise ValueError(f"Unknown quarantined sensors: {unknown_q}")

        active_sensors = [s for s in self.sensor_nodes if s not in effective_quarantined]
        if len(active_sensors) < self.min_active_sensors:
            raise ValueError(
                f"Active sensor count {len(active_sensors)} is below minimum {self.min_active_sensors}"
            )

        missing_active = [s for s in active_sensors if s not in pressures]
        if missing_active:
            raise ValueError(f"Incoming telemetry frame missing active sensors: {missing_active[:5]}")
        for s in active_sensors:
            val = pressures[s]
            if not np.isfinite(float(val)):
                raise ValueError(f"Non-finite active sensor reading for '{s}': {val}")

        ts_naive = _naive_utc_timestamp(reading_timestamp)
        if pd.isna(ts_naive):
            raise ValueError(f"Invalid reading_timestamp: {reading_timestamp!r}")

        self._maybe_warm_start(ts_naive)

        offset = self._day_offset_for_year(int(ts_naive.year))
        ts_idx = pd.DatetimeIndex([ts_naive])

        expected_all = expand_weekly_baseline(
            weekly_baseline=self._baseline_all_nodes,
            timestamps=ts_idx,
            timestep_minutes=self.timestep_minutes,
            day_offset=offset,
        )
        expected_all_vec = expected_all.iloc[0].to_numpy(dtype=np.float64)
        expected_sensors_vec = expected_all[self.sensor_nodes].iloc[0].to_numpy(dtype=np.float64)

        raw_res_vec = np.zeros(len(self.sensor_nodes), dtype=np.float64)
        for i, s in enumerate(self.sensor_nodes):
            if s in active_sensors:
                raw_res_vec[i] = expected_sensors_vec[i] - float(pressures[s])

        raw_df = pd.DataFrame([raw_res_vec], index=ts_idx, columns=self.sensor_nodes)
        calib_vec = self.calibrator.transform(raw_df, day_offset=offset).iloc[0].to_numpy(
            dtype=np.float64
        )
        for i, s in enumerate(self.sensor_nodes):
            if s in effective_quarantined:
                calib_vec[i] = 0.0

        self._buffer.append(calib_vec)
        self._step_counter += 1
        self._frames_processed += 1
        self._last_reading_ts = ts_naive

        is_warm = len(self._buffer) >= self.buffer_capacity
        max_score = 0.0
        top_link_id = ""
        top_suspects: list[dict[str, Any]] = []
        emitted_alerts: list[dict[str, Any]] = []

        obs_report = self.interpolator.compute_observability_report(
            effective_quarantined, min_sensors=self.min_active_sensors
        )
        dynamic_op = self.interpolator._get_resilience().get_operator(
            active_sensors, min_sensors=self.min_active_sensors
        )
        dynamic_obs_mask = dynamic_op.observable_edge_mask

        if is_warm:
            buf_arr = np.asarray(self._buffer, dtype=np.float64)
            base_mean = np.mean(buf_arr[: self.base_steps], axis=0)
            short_mean = np.mean(buf_arr[self.base_steps :], axis=0)
            delta_s = short_mean - base_mean
            for i, s in enumerate(self.sensor_nodes):
                if s in effective_quarantined:
                    delta_s[i] = 0.0

            e_vec = self.interpolator.edge_operator @ delta_s
            z_vec = np.abs(e_vec - self._edge_median) * self._inv_scale
            if self.detector.require_positive_drop:
                mid_drop = self.interpolator.edge_midpoint_operator @ delta_s
                z_vec = np.where(mid_drop > 0.0, z_vec, 0.0)

            # Mask newly unobservable / blind edges so they never fire false alarms
            z_vec = np.where(dynamic_obs_mask, z_vec, 0.0)

            top5_idx = np.argsort(-z_vec)[:5]
            for idx_np in top5_idx:
                i = int(idx_np)
                if z_vec[i] > 0.0:
                    top_suspects.append(
                        {"link_id": self.edge_ids[i], "score": round(float(z_vec[i]), 4)}
                    )

            best_idx = int(top5_idx[0])
            max_score = float(z_vec[best_idx])
            top_link_id = self.edge_ids[best_idx] if max_score > 0.0 else ""

            exceed = z_vec > self.alpha
            if not np.any(exceed):
                self._run_counts.fill(0)
            else:
                self._run_counts = np.where(exceed, self._run_counts + 1, 0)
                ready = np.flatnonzero(self._run_counts >= self.detector.persistence_steps)
                if ready.size > 0:
                    self._recent_alerts = [
                        (t_prev, link_prev)
                        for t_prev, link_prev in self._recent_alerts
                        if (self._step_counter - t_prev) < self.cooldown_steps
                    ]
                    ordered = ready[np.argsort(-z_vec[ready])]
                    detected_now = datetime.now(timezone.utc).isoformat()
                    for e_idx_np in ordered:
                        cand_link = self.edge_ids[int(e_idx_np)]
                        suppressed = any(
                            self.pipe_distance_fn(cand_link, prev_link) <= self.cooldown_radius_m
                            for _, prev_link in self._recent_alerts
                        )
                        if not suppressed:
                            route = self.router.route_to_link(cand_link)
                            alert_payload = {
                                "detected_at_utc": detected_now,
                                "reading_timestamp": ts_naive.tz_localize("UTC").isoformat(),
                                "detector_name": "adaptive_edge_residual",
                                "flagged_link_id": cand_link,
                                "score": round(float(z_vec[int(e_idx_np)]), 4),
                                "route": route.to_dict(),
                            }
                            emitted_alerts.append(alert_payload)
                            self._recent_alerts.append((self._step_counter, cand_link))
                            self._alerts_emitted += 1

            active_delta_dict = {
                s: float(delta_s[i]) for i, s in enumerate(self.sensor_nodes) if s in active_sensors
            }
            node_residuals, _ = self.interpolator.interpolate_partial(
                active_delta_dict, min_sensors=self.min_active_sensors
            )
        else:
            active_calib_dict = {
                s: float(calib_vec[i]) for i, s in enumerate(self.sensor_nodes) if s in active_sensors
            }
            node_residuals, _ = self.interpolator.interpolate_partial(
                active_calib_dict, min_sensors=self.min_active_sensors
            )

        active_pressures_dict = {s: float(pressures[s]) for s in active_sensors}
        est_node_pressures, _ = self.interpolator.interpolate_partial(
            active_pressures_dict, min_sensors=self.min_active_sensors
        )

        self._last_max_score = max_score
        self._last_top_link_id = top_link_id

        live_frame = {
            "reading_timestamp": ts_naive.tz_localize("UTC").isoformat(),
            "processed_at_utc": datetime.now(timezone.utc).isoformat(),
            "is_warm": is_warm,
            "alpha": self.alpha,
            "max_score": round(max_score, 4),
            "top_link_id": top_link_id,
            "alert_triggered": len(emitted_alerts) > 0,
            "top_suspects": top_suspects,
            "sensor_pressures": {s: round(float(pressures[s]), 3) for s in active_sensors},
            "sensor_residuals": {
                s: round(float(calib_vec[i]), 4)
                for i, s in enumerate(self.sensor_nodes)
                if s in active_sensors
            },
            "node_residuals": [round(float(v), 4) for v in node_residuals.tolist()],
            "node_pressures": [round(float(v), 2) for v in est_node_pressures.tolist()],
            "degraded_mode": True,
            "active_sensor_count": len(active_sensors),
            "quarantined_sensors": sorted(effective_quarantined),
            "observability_ratio": float(obs_report["observability_ratio"]),
        }
        res = dict(live_frame)
        res["frame"] = live_frame
        res["alerts"] = emitted_alerts
        return res


StreamingDetector = StreamingEdgeDetector
