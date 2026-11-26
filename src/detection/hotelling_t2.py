"""Hotelling's T² multivariate comparison baseline detector on the 33 pressure sensors."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import Any

import networkx as nx
import numpy as np
import pandas as pd
from scipy import stats

from src.detection.edge_residual import (
    MAD_TO_STD_SCALE,
    apply_persistence,
    compute_sensor_features,
)


def build_sensor_to_incident_link_map(
    graph: nx.Graph,
    sensor_nodes: Sequence[str],
) -> dict[str, str]:
    """Map each pressure sensor node deterministically to its shortest incident link ID."""
    mapping: dict[str, str] = {}
    for sensor in sensor_nodes:
        if sensor not in graph.nodes:
            raise ValueError(f"Sensor node '{sensor}' not found in graph.")
        incident = []
        for _, _, attrs in graph.edges(sensor, data=True):
            incident.append((float(attrs["length_m"]), str(attrs["link_id"])))
        if not incident:
            raise ValueError(f"Sensor node '{sensor}' has no incident edges.")
        incident.sort(key=lambda item: (item[0], item[1]))
        mapping[sensor] = incident[0][1]
    return mapping


class HotellingT2Detector:
    """Non-graph multivariate comparison baseline using Hotelling's T² on calibrated sensor residuals."""

    def __init__(
        self,
        sensor_nodes: Sequence[str],
        sensor_to_link: dict[str, str],
        window_steps: int,
        alpha: float,
        persistence_steps: int,
        cov_ridge: float,
        baseline_window_steps: int | None = None,
        require_positive_drop: bool = False,
    ) -> None:
        if window_steps < 1:
            raise ValueError(f"window_steps must be >= 1, got {window_steps}")
        if alpha <= 0.0:
            raise ValueError(f"alpha must be > 0, got {alpha}")
        if persistence_steps < 1:
            raise ValueError(f"persistence_steps must be >= 1, got {persistence_steps}")
        if cov_ridge <= 0.0:
            raise ValueError(f"cov_ridge must be > 0, got {cov_ridge}")
        if baseline_window_steps is not None and baseline_window_steps < 1:
            raise ValueError(f"baseline_window_steps must be >= 1, got {baseline_window_steps}")

        self.sensor_nodes = list(sensor_nodes)
        if not self.sensor_nodes:
            raise ValueError("sensor_nodes must not be empty.")
        missing_map = [s for s in self.sensor_nodes if s not in sensor_to_link]
        if missing_map:
            raise ValueError(f"sensor_to_link missing entries for: {missing_map}")

        self.sensor_to_link = dict(sensor_to_link)
        self.window_steps = int(window_steps)
        self.baseline_window_steps = (
            int(baseline_window_steps) if baseline_window_steps is not None else None
        )
        self.require_positive_drop = bool(require_positive_drop)
        self.alpha = float(alpha)
        self.persistence_steps = int(persistence_steps)
        self.cov_ridge = float(cov_ridge)

        self._center: np.ndarray | None = None
        self._inv_cov: np.ndarray | None = None
        self._score_median: float | None = None
        self._score_scale: float | None = None
        self._chi2_ucl_999: float | None = None

    @property
    def is_fitted(self) -> bool:
        return self._center is not None and self._inv_cov is not None

    @property
    def chi2_ucl_999(self) -> float:
        if self._chi2_ucl_999 is None:
            raise RuntimeError("HotellingT2Detector is not fitted.")
        return self._chi2_ucl_999

    def _transform_t2_stat(self, t2_vals: np.ndarray) -> np.ndarray:
        """Use linear Mahalanobis distance sqrt(T²) in adaptive mode, log1p(T²) in legacy static mode."""
        if self.baseline_window_steps is not None:
            return np.sqrt(np.maximum(0.0, t2_vals))
        return np.log1p(np.maximum(0.0, t2_vals))

    def _align_sensors(self, sensor_df: pd.DataFrame) -> pd.DataFrame:
        missing = [s for s in self.sensor_nodes if s not in sensor_df.columns]
        if missing:
            raise ValueError(f"Missing sensor columns for HotellingT2Detector: {missing}")
        return sensor_df[self.sensor_nodes]

    def fit(self, calib_sensor_residuals: pd.DataFrame) -> HotellingT2Detector:
        """Fit robust center, ridge-regularized inverse covariance, and calibration scale."""
        aligned = self._align_sensors(calib_sensor_residuals)
        feat_s = compute_sensor_features(aligned, self.window_steps, self.baseline_window_steps)
        valid_s = feat_s[np.all(np.isfinite(feat_s), axis=1)]
        if len(valid_s) < 2:
            raise ValueError(
                f"Need at least 2 valid rolling calibration rows, got {len(valid_s)}."
            )

        p = len(self.sensor_nodes)
        center = np.median(valid_s, axis=0)
        centered = valid_s - center

        cov = np.cov(centered, rowvar=False)
        cov = np.atleast_2d(cov).astype(np.float64)
        mean_var = float(np.trace(cov)) / float(p)
        ridge = max(self.cov_ridge * mean_var, 1e-6)
        cov_reg = cov + ridge * np.eye(p, dtype=np.float64)
        inv_cov = np.linalg.inv(cov_reg)

        t2_calib = np.maximum(0.0, np.einsum("ij,jk,ik->i", centered, inv_cov, centered))
        transformed = self._transform_t2_stat(t2_calib)
        med = float(np.median(transformed))
        mad = float(np.median(np.abs(transformed - med)))
        scale = max(MAD_TO_STD_SCALE * mad, 1e-6)

        self._center = center
        self._inv_cov = inv_cov
        self._score_median = med
        self._score_scale = scale
        self._chi2_ucl_999 = float(stats.chi2.ppf(0.999, df=p))
        return self

    def score(
        self,
        sensor_residuals: pd.DataFrame,
        alpha: float | None = None,
        persistence_steps: int | None = None,
    ) -> pd.DataFrame:
        """Score a sensor residual time series with Hotelling's T² and map alarms to top-drop sensor."""
        if not self.is_fitted:
            raise RuntimeError("HotellingT2Detector must be fitted before calling score().")
        assert self._center is not None
        assert self._inv_cov is not None
        assert self._score_median is not None
        assert self._score_scale is not None

        thresh = float(self.alpha if alpha is None else alpha)
        persist = int(self.persistence_steps if persistence_steps is None else persistence_steps)

        aligned = self._align_sensors(sensor_residuals)
        feat_s = compute_sensor_features(aligned, self.window_steps, self.baseline_window_steps)
        n_steps = len(aligned)
        valid_mask = np.all(np.isfinite(feat_s), axis=1)

        raw_t2 = np.zeros(n_steps, dtype=np.float32)
        z_scores = np.zeros(n_steps, dtype=np.float32)
        top_sensors = [""] * n_steps
        flagged_links = [""] * n_steps

        valid_idx = np.flatnonzero(valid_mask)
        if len(valid_idx) > 0:
            raw_valid = feat_s[valid_idx]
            centered = raw_valid - self._center
            t2_vals = np.maximum(0.0, np.einsum("ij,jk,ik->i", centered, self._inv_cov, centered))
            z_vals = (self._transform_t2_stat(t2_vals) - self._score_median) / self._score_scale

            if self.require_positive_drop:
                top_contributor = np.argmax(np.abs(centered), axis=1)
                top_drop = raw_valid[np.arange(len(valid_idx)), top_contributor]
                z_vals = np.where(top_drop > 0.0, z_vals, 0.0)

            raw_t2[valid_idx] = t2_vals.astype(np.float32)
            z_scores[valid_idx] = z_vals.astype(np.float32)

            top_idx = np.argmax(centered, axis=1)
            for row_i, s_i in zip(valid_idx.tolist(), top_idx.tolist()):
                sensor_id = self.sensor_nodes[s_i]
                top_sensors[row_i] = sensor_id
                flagged_links[row_i] = self.sensor_to_link[sensor_id]

        raw_exceed = valid_mask & (z_scores > thresh)
        is_alarm = apply_persistence(raw_exceed, persist)

        return pd.DataFrame(
            {
                "t2_raw": raw_t2,
                "score": z_scores,
                "is_valid": valid_mask,
                "raw_exceed": raw_exceed,
                "is_alarm": is_alarm,
                "top_sensor_id": top_sensors,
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
    ) -> pd.DataFrame:
        """Emit discrete alert events from Hotelling's T² using identical spatial-temporal cooldown."""
        if cooldown_steps < 1:
            raise ValueError(f"cooldown_steps must be >= 1, got {cooldown_steps}")
        if cooldown_radius_m < 0.0:
            raise ValueError(f"cooldown_radius_m must be >= 0, got {cooldown_radius_m}")

        scored = self.score(sensor_residuals, alpha=alpha, persistence_steps=persistence_steps)
        alarm_positions = np.flatnonzero(scored["is_alarm"].to_numpy(dtype=bool))

        recent_alerts: list[tuple[int, str]] = []
        events: list[dict[str, Any]] = []
        event_id = 0

        for pos_np in alarm_positions:
            t_global = int(pos_np)
            cand_link = str(scored["flagged_link_id"].iloc[t_global])
            if not cand_link:
                continue

            recent_alerts = [
                (t_prev, link_prev)
                for t_prev, link_prev in recent_alerts
                if (t_global - t_prev) < cooldown_steps
            ]
            suppressed = any(
                pipe_distance_fn(cand_link, prev_link) <= cooldown_radius_m
                for _, prev_link in recent_alerts
            )
            if not suppressed:
                event_id += 1
                events.append(
                    {
                        "event_id": event_id,
                        "timestamp": scored.index[t_global],
                        "step_index": t_global,
                        "flagged_link_id": cand_link,
                        "score": float(scored["score"].iloc[t_global]),
                    }
                )
                recent_alerts.append((t_global, cand_link))

        columns = ["event_id", "timestamp", "step_index", "flagged_link_id", "score"]
        return pd.DataFrame(events, columns=columns)
