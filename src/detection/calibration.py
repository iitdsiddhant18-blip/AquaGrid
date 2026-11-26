"""Sensor residual computation and leak-resistant historical median bias calibration."""

from __future__ import annotations

from typing import Literal

import numpy as np
import pandas as pd

from src.data.hydraulic_baseline import expand_weekly_baseline


def compute_raw_sensor_residuals(
    weekly_baseline: pd.DataFrame,
    observed_pressures: pd.DataFrame,
    timestep_minutes: int,
    day_offset: int,
) -> pd.DataFrame:
    """Compute raw sensor residuals (expected_nominal - observed).

    Positive residuals indicate observed pressure dropped below nominal healthy pressure.
    """
    sensor_cols = list(observed_pressures.columns)
    expected = expand_weekly_baseline(
        weekly_baseline=weekly_baseline,
        timestamps=observed_pressures.index,
        timestep_minutes=timestep_minutes,
        day_offset=day_offset,
        columns=sensor_cols,
    )
    raw = (
        expected.to_numpy(dtype=np.float32) - observed_pressures.to_numpy(dtype=np.float32)
    )
    return pd.DataFrame(raw, index=observed_pressures.index, columns=sensor_cols)


class SensorResidualCalibrator:
    """Removes systematic nominal-model mismatch using robust median profiles fit on historical data."""

    def __init__(
        self,
        timestep_minutes: int,
        profile_period: Literal["daily", "weekly"] = "daily",
    ) -> None:
        if 1440 % timestep_minutes != 0:
            raise ValueError(f"1440 must be divisible by timestep_minutes={timestep_minutes}")
        if profile_period not in {"daily", "weekly"}:
            raise ValueError(f"profile_period must be 'daily' or 'weekly', got {profile_period!r}")

        self.timestep_minutes = int(timestep_minutes)
        self.profile_period = profile_period
        self.steps_per_day = 1440 // self.timestep_minutes
        self.num_bins = self.steps_per_day if profile_period == "daily" else self.steps_per_day * 7

        self._sensor_columns: list[str] | None = None
        self._median_profile: np.ndarray | None = None  # shape (num_bins, n_sensors)

    @property
    def is_fitted(self) -> bool:
        return self._median_profile is not None and self._sensor_columns is not None

    def _bin_indices(self, timestamps: pd.DatetimeIndex, day_offset: int = 0) -> np.ndarray:
        if not isinstance(timestamps, pd.DatetimeIndex):
            timestamps = pd.DatetimeIndex(timestamps)
        step_of_day = (timestamps.hour * 60 + timestamps.minute) // self.timestep_minutes
        if self.profile_period == "daily":
            return step_of_day.to_numpy(dtype=np.int64)
        step_of_week = ((timestamps.day_of_week + day_offset) % 7) * self.steps_per_day + step_of_day
        return step_of_week.to_numpy(dtype=np.int64) % self.num_bins

    def fit(
        self,
        calib_raw_residuals: pd.DataFrame,
        day_offset: int = 0,
    ) -> SensorResidualCalibrator:
        """Fit per-sensor periodic median offset strictly on historical calibration residuals."""
        if calib_raw_residuals.empty:
            raise ValueError("Cannot fit SensorResidualCalibrator on empty DataFrame.")

        bins = self._bin_indices(calib_raw_residuals.index, day_offset=day_offset)
        grouped = calib_raw_residuals.groupby(bins).median()

        global_median = calib_raw_residuals.median(axis=0).to_numpy(dtype=np.float32)
        profile = np.repeat(global_median[None, :], self.num_bins, axis=0)
        for bin_id, row in grouped.iterrows():
            profile[int(bin_id)] = row.to_numpy(dtype=np.float32)

        self._sensor_columns = list(calib_raw_residuals.columns)
        self._median_profile = profile.astype(np.float32)
        return self

    def transform(
        self,
        raw_residuals: pd.DataFrame,
        day_offset: int = 0,
    ) -> pd.DataFrame:
        """Subtract the frozen historical median bias profile from raw sensor residuals."""
        if not self.is_fitted or self._median_profile is None or self._sensor_columns is None:
            raise RuntimeError("SensorResidualCalibrator must be fitted before calling transform().")

        cols = list(raw_residuals.columns)
        if cols != self._sensor_columns:
            missing = [c for c in self._sensor_columns if c not in cols]
            if missing:
                raise ValueError(f"Missing sensor columns in transform(): {missing}")
            raw_residuals = raw_residuals[self._sensor_columns]

        bins = self._bin_indices(raw_residuals.index, day_offset=day_offset)
        corrected = (
            raw_residuals.to_numpy(dtype=np.float32) - self._median_profile[bins]
        )
        return pd.DataFrame(corrected, index=raw_residuals.index, columns=self._sensor_columns)
