"""Official BattLeDIM 2020 spatial-temporal leak evaluation harness (300 m pipe distance + lifetime)."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import networkx as nx
import numpy as np
import pandas as pd


class PipeDistanceLookup:
    """Exact pipe-network midpoint-to-midpoint shortest-path distance calculator on L-Town."""

    def __init__(self, graph: nx.Graph) -> None:
        if graph.number_of_nodes() == 0 or graph.number_of_edges() == 0:
            raise ValueError("Cannot build PipeDistanceLookup on an empty graph.")

        self._link_endpoints: dict[str, tuple[str, str, float]] = {}
        for u, v, attrs in graph.edges(data=True):
            link_id = str(attrs["link_id"])
            length_m = float(attrs["length_m"])
            self._link_endpoints[link_id] = (str(u), str(v), length_m)

        self._node_dists: dict[str, dict[str, float]] = dict(
            nx.all_pairs_dijkstra_path_length(graph, weight="length_m")
        )
        self._distance_cache: dict[tuple[str, str], float] = {}

    def has_link(self, link_id: str) -> bool:
        return link_id in self._link_endpoints

    def distance_m(self, link_a: str, link_b: str) -> float:
        """Return shortest pipe-network distance in metres between the midpoints of two links."""
        if link_a not in self._link_endpoints:
            raise KeyError(f"Unknown link_id: {link_a!r}")
        if link_b not in self._link_endpoints:
            raise KeyError(f"Unknown link_id: {link_b!r}")
        if link_a == link_b:
            return 0.0

        pair = (link_a, link_b) if link_a <= link_b else (link_b, link_a)
        cached = self._distance_cache.get(pair)
        if cached is not None:
            return cached

        u1, v1, len1 = self._link_endpoints[link_a]
        u2, v2, len2 = self._link_endpoints[link_b]

        best = float("inf")
        for n1 in (u1, v1):
            d_map = self._node_dists.get(n1, {})
            for n2 in (u2, v2):
                d = d_map.get(n2, float("inf"))
                if d < best:
                    best = d
        if not np.isfinite(best):
            dist = float("inf")
        else:
            dist = float(0.5 * len1 + best + 0.5 * len2)
        self._distance_cache[pair] = dist
        return dist


def evaluate_battledim_events(
    events_df: pd.DataFrame,
    ground_truth_leaks: pd.DataFrame,
    pipe_distance_fn: Callable[[str, str], float],
    max_distance_m: float,
    eval_year: int,
) -> dict[str, Any]:
    """Score predicted alarm events against BattLeDIM ground-truth leaks.

    Rules:
    - Each ground-truth leak is active during [start_time, end_time].
    - Predicted events are processed chronologically.
    - An event matches an unmatched leak iff start_time <= timestamp <= end_time
      AND pipe_distance_fn(flagged_link_id, true_link_id) <= max_distance_m.
    - Ties break by smallest distance, then earliest leak start_time.
    - Each leak can match at most once (TP); every other event counts strictly as FP.
    """
    if max_distance_m < 0.0:
        raise ValueError(f"max_distance_m must be >= 0, got {max_distance_m}")

    year_start = pd.Timestamp(f"{eval_year}-01-01 00:00:00")
    gt = ground_truth_leaks.copy().reset_index(drop=True)
    gt["start_time"] = pd.to_datetime(gt["start_time"])
    gt["end_time"] = pd.to_datetime(gt["end_time"])

    matched_leaks: dict[int, dict[str, Any]] = {}
    unmatched_events: list[dict[str, Any]] = []
    duplicate_of_matched_count = 0

    if not events_df.empty:
        ev = events_df.copy()
        ev["timestamp"] = pd.to_datetime(ev["timestamp"])
        ev = ev.sort_values("timestamp").reset_index(drop=True)

        for _, row in ev.iterrows():
            t_alarm = pd.Timestamp(row["timestamp"])
            flagged_link = str(row["flagged_link_id"])
            score_val = float(row["score"]) if "score" in row else 0.0

            candidates: list[tuple[float, pd.Timestamp, int]] = []
            already_matched_hit = False

            for leak_idx, leak in gt.iterrows():
                if not (leak["start_time"] <= t_alarm <= leak["end_time"]):
                    continue
                dist_m = float(pipe_distance_fn(flagged_link, str(leak["link_id"])))
                if dist_m <= max_distance_m:
                    if int(leak_idx) in matched_leaks:
                        already_matched_hit = True
                    else:
                        candidates.append((dist_m, pd.Timestamp(leak["start_time"]), int(leak_idx)))

            if candidates:
                candidates.sort(key=lambda item: (item[0], item[1]))
                best_dist, _, best_idx = candidates[0]
                leak = gt.iloc[best_idx]
                eff_start = max(pd.Timestamp(leak["start_time"]), year_start)
                delay_from_start_h = (t_alarm - pd.Timestamp(leak["start_time"])).total_seconds() / 3600.0
                delay_in_year_h = (t_alarm - eff_start).total_seconds() / 3600.0

                matched_leaks[best_idx] = {
                    "true_link_id": str(leak["link_id"]),
                    "leak_type": str(leak.get("leak_type", "unknown")),
                    "started_in_eval_year": bool(pd.Timestamp(leak["start_time"]) >= year_start),
                    "leak_start_time": str(leak["start_time"]),
                    "leak_end_time": str(leak["end_time"]),
                    "alarm_time": str(t_alarm),
                    "flagged_link_id": flagged_link,
                    "distance_m": round(best_dist, 2),
                    "delay_from_leak_start_hours": round(delay_from_start_h, 3),
                    "delay_in_eval_year_hours": round(delay_in_year_h, 3),
                    "alarm_score": round(score_val, 4),
                }
            else:
                if already_matched_hit:
                    duplicate_of_matched_count += 1
                unmatched_events.append(
                    {
                        "alarm_time": str(t_alarm),
                        "flagged_link_id": flagged_link,
                        "score": round(score_val, 4),
                        "was_duplicate_of_matched_leak": already_matched_hit,
                    }
                )

    tp = len(matched_leaks)
    fn = int(len(gt) - tp)
    fp = len(unmatched_events)

    precision = float(tp / (tp + fp)) if (tp + fp) > 0 else 0.0
    recall = float(tp / (tp + fn)) if (tp + fn) > 0 else 0.0
    f1 = float(2.0 * precision * recall / (precision + recall)) if (precision + recall) > 0 else 0.0

    delays_all = [m["delay_in_eval_year_hours"] for m in matched_leaks.values()]
    median_delay_all = round(float(np.median(delays_all)), 3) if delays_all else None

    # Transparent breakdown: leaks that newly started during eval_year vs carried over from prior year
    new_indices = [
        int(idx) for idx, leak in gt.iterrows() if pd.Timestamp(leak["start_time"]) >= year_start
    ]
    tp_new = sum(1 for idx in new_indices if idx in matched_leaks)
    fn_new = len(new_indices) - tp_new
    recall_new = float(tp_new / len(new_indices)) if new_indices else 0.0
    delays_new = [matched_leaks[idx]["delay_from_leak_start_hours"] for idx in new_indices if idx in matched_leaks]
    median_delay_new = round(float(np.median(delays_new)), 3) if delays_new else None

    missed_leaks = [
        {
            "true_link_id": str(gt.iloc[idx]["link_id"]),
            "leak_type": str(gt.iloc[idx].get("leak_type", "unknown")),
            "started_in_eval_year": bool(pd.Timestamp(gt.iloc[idx]["start_time"]) >= year_start),
            "leak_start_time": str(gt.iloc[idx]["start_time"]),
            "leak_end_time": str(gt.iloc[idx]["end_time"]),
        }
        for idx in range(len(gt))
        if idx not in matched_leaks
    ]

    return {
        "eval_year": int(eval_year),
        "max_distance_m": float(max_distance_m),
        "total_ground_truth_leaks": int(len(gt)),
        "total_predicted_events": int(len(events_df)),
        "tp": int(tp),
        "fp": int(fp),
        "fp_duplicate_of_matched_leak": int(duplicate_of_matched_count),
        "fn": int(fn),
        "precision": round(precision, 4),
        "recall_tpr": round(recall, 4),
        "f1_score": round(f1, 4),
        "median_detection_delay_hours": median_delay_all,
        "new_leaks_started_in_year": {
            "total": int(len(new_indices)),
            "tp": int(tp_new),
            "fn": int(fn_new),
            "recall_tpr": round(recall_new, 4),
            "median_detection_delay_hours": median_delay_new,
        },
        "matched_leaks": [matched_leaks[k] for k in sorted(matched_leaks.keys())],
        "missed_leaks": missed_leaks,
        "false_positive_sample": unmatched_events[:15],
    }


def select_best_alpha(sweep_results: list[dict[str, Any]]) -> dict[str, Any]:
    """Select best threshold alpha from 2018 validation sweep (max F1, then max recall, then min FP)."""
    if not sweep_results:
        raise ValueError("sweep_results must not be empty.")
    return max(
        sweep_results,
        key=lambda row: (
            float(row["f1_score"]),
            float(row["recall_tpr"]),
            -int(row["fp"]),
            -float(row["alpha"]),
        ),
    )
