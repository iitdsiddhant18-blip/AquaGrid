"""Graph Edge-Residual Leak Detector with static/adaptive baselines, repair gate & spatial cooldown."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import numpy as np
import pandas as pd

from src.detection.laplacian import GraphHarmonicInterpolator

MAD_TO_STD_SCALE = 1.4826


def apply_persistence(raw_exceed: np.ndarray, persistence_steps: int) -> np.ndarray:
    """Return True at index t iff raw_exceed is True for persistence_steps consecutive steps ending at t."""
    if persistence_steps < 1:
        raise ValueError(f"persistence_steps must be >= 1, got {persistence_steps}")
    flags = np.asarray(raw_exceed, dtype=bool)
    out = np.zeros(len(flags), dtype=bool)
    run = 0
    for i, val in enumerate(flags):
        if val:
            run += 1
            if run >= persistence_steps:
                out[i] = True
        else:
            run = 0
    return out


def rolling_mean_sensors(sensor_df: pd.DataFrame, window_steps: int) -> np.ndarray:
    """Compute exact trailing rolling mean of sensor residuals (returns NaN during warm-up)."""
    if window_steps < 1:
        raise ValueError(f"window_steps must be >= 1, got {window_steps}")
    rolled = sensor_df.rolling(window=window_steps, min_periods=window_steps).mean()
    return rolled.to_numpy(dtype=np.float64)


def compute_sensor_features(
    sensor_df: pd.DataFrame,
    window_steps: int,
    baseline_window_steps: int | None = None,
) -> np.ndarray:
    """Compute rolling sensor features: static trailing mean or adaptive (short - lagged baseline) mean."""
    if window_steps < 1:
        raise ValueError(f"window_steps must be >= 1, got {window_steps}")
    short_mean = sensor_df.rolling(window=window_steps, min_periods=window_steps).mean()
    if baseline_window_steps is None:
        return short_mean.to_numpy(dtype=np.float64)

    if baseline_window_steps < 1:
        raise ValueError(f"baseline_window_steps must be >= 1, got {baseline_window_steps}")
    base_mean = (
        sensor_df.rolling(window=baseline_window_steps, min_periods=baseline_window_steps)
        .mean()
        .shift(window_steps)
    )
    return (short_mean - base_mean).to_numpy(dtype=np.float64)


def extract_alarm_episodes(
    detections_df: pd.DataFrame,
    merge_gap_steps: int,
) -> pd.DataFrame:
    """Collapse consecutive or closely-spaced alarm steps into discrete alert episodes."""
    columns = [
        "episode_id",
        "start_time",
        "peak_time",
        "end_time",
        "duration_steps",
        "peak_score",
        "flagged_link_id",
        "first_flagged_link_id",
    ]
    if detections_df.empty or not bool(detections_df["is_alarm"].any()):
        return pd.DataFrame(columns=columns)

    alarm_positions = np.flatnonzero(detections_df["is_alarm"].to_numpy(dtype=bool))
    episodes: list[dict[str, Any]] = []

    ep_start = int(alarm_positions[0])
    ep_prev = ep_start

    def _finalize_episode(start_pos: int, end_pos: int, ep_id: int) -> dict[str, Any]:
        window_slice = detections_df.iloc[start_pos : end_pos + 1]
        alarm_slice = window_slice[window_slice["is_alarm"]]
        peak_pos = int(np.argmax(alarm_slice["score"].to_numpy(dtype=np.float64)))
        peak_row = alarm_slice.iloc[peak_pos]
        first_row = alarm_slice.iloc[0]
        return {
            "episode_id": ep_id,
            "start_time": detections_df.index[start_pos],
            "peak_time": alarm_slice.index[peak_pos],
            "end_time": detections_df.index[end_pos],
            "duration_steps": int(end_pos - start_pos + 1),
            "peak_score": float(peak_row["score"]),
            "flagged_link_id": str(peak_row["flagged_link_id"]),
            "first_flagged_link_id": str(first_row["flagged_link_id"]),
        }

    ep_counter = 1
    for pos_np in alarm_positions[1:]:
        pos = int(pos_np)
        if (pos - ep_prev) > merge_gap_steps:
            episodes.append(_finalize_episode(ep_start, ep_prev, ep_counter))
            ep_counter += 1
            ep_start = pos
        ep_prev = pos

    episodes.append(_finalize_episode(ep_start, ep_prev, ep_counter))
    return pd.DataFrame(episodes, columns=columns)


class EdgeResidualDetector:
    """Detects and localises leaks via rolling edge-residual robust z-scores over a weighted graph."""

    def __init__(
        self,
        interpolator: GraphHarmonicInterpolator,
        window_steps: int,
        alpha: float,
        persistence_steps: int,
        min_edge_mad_m: float,
        baseline_window_steps: int | None = None,
        require_positive_drop: bool = False,
    ) -> None:
        if window_steps < 1:
            raise ValueError(f"window_steps must be >= 1, got {window_steps}")
        if alpha <= 0.0:
            raise ValueError(f"alpha must be > 0, got {alpha}")
        if persistence_steps < 1:
            raise ValueError(f"persistence_steps must be >= 1, got {persistence_steps}")
        if min_edge_mad_m <= 0.0:
            raise ValueError(f"min_edge_mad_m must be > 0, got {min_edge_mad_m}")
        if baseline_window_steps is not None and baseline_window_steps < 1:
            raise ValueError(f"baseline_window_steps must be >= 1, got {baseline_window_steps}")

        self.interpolator = interpolator
        self.window_steps = int(window_steps)
        self.baseline_window_steps = (
            int(baseline_window_steps) if baseline_window_steps is not None else None
        )
        self.require_positive_drop = bool(require_positive_drop)
        self.alpha = float(alpha)
        self.persistence_steps = int(persistence_steps)
        self.min_edge_mad_m = float(min_edge_mad_m)

        self._edge_median: np.ndarray | None = None
        self._edge_scale: np.ndarray | None = None
        self._active_edge_mask: np.ndarray | None = None

    @property
    def is_fitted(self) -> bool:
        return (
            self._edge_median is not None
            and self._edge_scale is not None
            and self._active_edge_mask is not None
        )

    @property
    def num_active_edges(self) -> int:
        if self._active_edge_mask is None:
            return 0
        return int(np.sum(self._active_edge_mask))

    def _align_sensors(self, sensor_df: pd.DataFrame) -> pd.DataFrame:
        required = self.interpolator.sensor_nodes
        missing = [s for s in required if s not in sensor_df.columns]
        if missing:
            raise ValueError(f"Missing sensor columns for EdgeResidualDetector: {missing}")
        return sensor_df[required]

    def fit(self, calib_sensor_residuals: pd.DataFrame, edge_chunk_size: int = 128) -> EdgeResidualDetector:
        """Fit per-edge robust median and MAD scale strictly on historical calibration residuals."""
        aligned = self._align_sensors(calib_sensor_residuals)
        feat_s = compute_sensor_features(aligned, self.window_steps, self.baseline_window_steps)
        valid_mask = np.all(np.isfinite(feat_s), axis=1)
        valid_s = feat_s[valid_mask]
        if len(valid_s) == 0:
            raise ValueError(
                f"Calibration data length ({len(aligned)}) is too short for "
                f"window_steps={self.window_steps}, baseline_window_steps={self.baseline_window_steps}."
            )

        n_edges = self.interpolator.num_edges
        edge_op = self.interpolator.edge_operator
        medians = np.zeros(n_edges, dtype=np.float64)
        scales = np.zeros(n_edges, dtype=np.float64)

        for start in range(0, n_edges, edge_chunk_size):
            end = min(start + edge_chunk_size, n_edges)
            e_chunk = valid_s @ edge_op[start:end].T
            med_chunk = np.median(e_chunk, axis=0)
            mad_chunk = np.median(np.abs(e_chunk - med_chunk), axis=0)
            medians[start:end] = med_chunk
            scales[start:end] = MAD_TO_STD_SCALE * mad_chunk

        active_mask = self.interpolator.observable_edge_mask & (scales >= self.min_edge_mad_m)
        if not np.any(active_mask):
            raise ValueError("No active edges remained after calibration (all scales below min_edge_mad_m).")

        self._edge_median = medians
        self._edge_scale = scales
        self._active_edge_mask = active_mask
        return self

    def score(
        self,
        sensor_residuals: pd.DataFrame,
        alpha: float | None = None,
        persistence_steps: int | None = None,
        time_chunk_size: int = 10000,
    ) -> pd.DataFrame:
        """Score a sensor residual time series, returning per-timestep max edge z-score and alarms."""
        if not self.is_fitted:
            raise RuntimeError("EdgeResidualDetector must be fitted before calling score().")
        assert self._edge_median is not None
        assert self._edge_scale is not None
        assert self._active_edge_mask is not None

        thresh = float(self.alpha if alpha is None else alpha)
        persist = int(self.persistence_steps if persistence_steps is None else persistence_steps)

        aligned = self._align_sensors(sensor_residuals)
        feat_s = compute_sensor_features(aligned, self.window_steps, self.baseline_window_steps)
        n_steps = len(aligned)

        max_scores = np.zeros(n_steps, dtype=np.float32)
        best_edge_indices = np.full(n_steps, -1, dtype=np.int32)
        valid_mask = np.all(np.isfinite(feat_s), axis=1)

        edge_op = self.interpolator.edge_operator
        mid_op = self.interpolator.edge_midpoint_operator
        inv_scale = np.where(
            self._active_edge_mask,
            1.0 / np.where(self._active_edge_mask, self._edge_scale, 1.0),
            0.0,
        )

        for start in range(0, n_steps, time_chunk_size):
            end = min(start + time_chunk_size, n_steps)
            chunk_valid = valid_mask[start:end]
            if not np.any(chunk_valid):
                continue
            local_valid_idx = np.flatnonzero(chunk_valid)
            s_block = feat_s[start + local_valid_idx]
            e_chunk = s_block @ edge_op.T
            z_chunk = np.abs(e_chunk - self._edge_median) * inv_scale
            if self.require_positive_drop:
                mid_chunk = s_block @ mid_op.T
                z_chunk = np.where(mid_chunk > 0.0, z_chunk, 0.0)
            arg_max = np.argmax(z_chunk, axis=1)
            val_max = z_chunk[np.arange(len(local_valid_idx)), arg_max]
            max_scores[start + local_valid_idx] = val_max.astype(np.float32)
            best_edge_indices[start + local_valid_idx] = arg_max.astype(np.int32)

        raw_exceed = valid_mask & (max_scores > thresh)
        is_alarm = apply_persistence(raw_exceed, persist)

        edge_ids = self.interpolator.edge_ids
        flagged_links = [
            edge_ids[idx] if idx >= 0 else "" for idx in best_edge_indices.tolist()
        ]

        return pd.DataFrame(
            {
                "score": max_scores,
                "is_valid": valid_mask,
                "raw_exceed": raw_exceed,
                "is_alarm": is_alarm,
                "flagged_link_id": flagged_links,
            },
            index=aligned.index,
        )

    def detect_events(
        self,
        sensor_residuals: pd.DataFrame,
        pipe_distance_fn: Callable[[str, str], float],
        cooldown_steps: int,
        cooldown_radius_m: float,
        alpha: float | None = None,
        persistence_steps: int | None = None,
        time_chunk_size: int = 5000,
    ) -> pd.DataFrame:
        """Emit discrete leak alert events using per-edge persistence and spatial-temporal cooldown."""
        if not self.is_fitted:
            raise RuntimeError("EdgeResidualDetector must be fitted before calling detect_events().")
        assert self._edge_median is not None
        assert self._edge_scale is not None
        assert self._active_edge_mask is not None

        if cooldown_steps < 1:
            raise ValueError(f"cooldown_steps must be >= 1, got {cooldown_steps}")
        if cooldown_radius_m < 0.0:
            raise ValueError(f"cooldown_radius_m must be >= 0, got {cooldown_radius_m}")

        thresh = float(self.alpha if alpha is None else alpha)
        persist = int(self.persistence_steps if persistence_steps is None else persistence_steps)

        aligned = self._align_sensors(sensor_residuals)
        feat_s = compute_sensor_features(aligned, self.window_steps, self.baseline_window_steps)
        n_steps = len(aligned)
        valid_mask = np.all(np.isfinite(feat_s), axis=1)

        edge_op = self.interpolator.edge_operator
        mid_op = self.interpolator.edge_midpoint_operator
        edge_ids = self.interpolator.edge_ids
        n_edges = self.interpolator.num_edges
        inv_scale = np.where(
            self._active_edge_mask,
            1.0 / np.where(self._active_edge_mask, self._edge_scale, 1.0),
            0.0,
        )

        run_counts = np.zeros(n_edges, dtype=np.int32)
        recent_alerts: list[tuple[int, str]] = []
        events: list[dict[str, Any]] = []
        event_id = 0

        for start in range(0, n_steps, time_chunk_size):
            end = min(start + time_chunk_size, n_steps)
            chunk_valid = valid_mask[start:end]
            if not np.any(chunk_valid):
                run_counts.fill(0)
                continue

            s_chunk = np.where(chunk_valid[:, None], feat_s[start:end], 0.0)
            e_chunk = s_chunk @ edge_op.T
            z_chunk = np.abs(e_chunk - self._edge_median) * inv_scale
            if self.require_positive_drop:
                mid_chunk = s_chunk @ mid_op.T
                z_chunk = np.where(mid_chunk > 0.0, z_chunk, 0.0)
            z_chunk[~chunk_valid, :] = 0.0

            exceed_chunk = z_chunk > thresh
            any_exceed = np.any(exceed_chunk, axis=1)

            for local_i in range(end - start):
                t_global = start + local_i
                if not any_exceed[local_i]:
                    run_counts.fill(0)
                    continue

                ex_row = exceed_chunk[local_i]
                run_counts = np.where(ex_row, run_counts + 1, 0)
                ready = np.flatnonzero(run_counts >= persist)
                if ready.size == 0:
                    continue

                recent_alerts = [
                    (t_prev, link_prev)
                    for t_prev, link_prev in recent_alerts
                    if (t_global - t_prev) < cooldown_steps
                ]

                z_row = z_chunk[local_i]
                ordered = ready[np.argsort(-z_row[ready])]
                for e_idx_np in ordered:
                    cand_link = edge_ids[int(e_idx_np)]
                    suppressed = any(
                        pipe_distance_fn(cand_link, prev_link) <= cooldown_radius_m
                        for _, prev_link in recent_alerts
                    )
                    if not suppressed:
                        event_id += 1
                        events.append(
                            {
                                "event_id": event_id,
                                "timestamp": aligned.index[t_global],
                                "step_index": int(t_global),
                                "flagged_link_id": cand_link,
                                "score": float(z_row[int(e_idx_np)]),
                            }
                        )
                        recent_alerts.append((t_global, cand_link))

        columns = ["event_id", "timestamp", "step_index", "flagged_link_id", "score"]
        return pd.DataFrame(events, columns=columns)
