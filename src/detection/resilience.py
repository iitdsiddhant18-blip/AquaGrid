"""Dynamic reduced-sensor harmonic Laplacian interpolation and observability analysis."""

from __future__ import annotations

from collections import OrderedDict
from dataclasses import dataclass
from typing import Any, Iterable, Mapping, Sequence

import networkx as nx
import numpy as np
from scipy import sparse
from scipy.sparse.linalg import splu


def _edge_length_m(edge_data: Mapping[str, Any]) -> float:
    for key in ("length_m", "weight", "length"):
        if key in edge_data and edge_data[key] is not None:
            val = float(edge_data[key])
            if np.isfinite(val) and val > 0.0:
                return val
    return 1.0


def _edge_link_id(u: str, v: str, edge_data: Mapping[str, Any]) -> str:
    raw = edge_data.get("link_id") or edge_data.get("id")
    return str(raw) if raw is not None else f"{u}-{v}"


@dataclass(frozen=True)
class SubsetOperator:
    """Precomputed harmonic interpolation basis for a specific active sensor subset."""

    active_sensors: tuple[str, ...]
    dropped_sensors: tuple[str, ...]
    basis_matrix: np.ndarray  # shape (num_nodes, len(active_sensors))
    observable_edge_mask: np.ndarray  # shape (num_edges,), dtype bool
    observable_edge_count: int


class DynamicLaplacianResilience:
    """Cached reduced-sensor harmonic interpolator over a weighted hydraulic graph."""

    def __init__(
        self,
        graph: nx.Graph,
        all_sensor_ids: Sequence[str],
        node_order: Sequence[str] | None = None,
        edge_order: Sequence[tuple[str, str, str]] | None = None,
        observability_tol: float = 1e-9,
        max_cache_size: int = 64,
    ) -> None:
        if max_cache_size < 1:
            raise ValueError(f"max_cache_size must be >= 1, got {max_cache_size}")

        self.graph = graph
        self.node_ids: tuple[str, ...] = tuple(
            node_order if node_order is not None else sorted(str(n) for n in graph.nodes())
        )
        self.node_to_idx: dict[str, int] = {n: i for i, n in enumerate(self.node_ids)}

        if edge_order is not None:
            self.edges: tuple[tuple[str, str, str], ...] = tuple(edge_order)
        else:
            parsed: list[tuple[str, str, str]] = []
            for u, v, data in graph.edges(data=True):
                parsed.append((str(u), str(v), _edge_link_id(str(u), str(v), data)))
            parsed.sort(key=lambda item: item[2])
            self.edges = tuple(parsed)

        self.all_sensors: tuple[str, ...] = tuple(all_sensor_ids)
        self.all_sensor_set: frozenset[str] = frozenset(self.all_sensors)
        for sid in self.all_sensors:
            if sid not in self.node_to_idx:
                raise ValueError(f"Sensor '{sid}' is not present in graph nodes.")

        self.observability_tol = float(observability_tol)
        self.max_cache_size = int(max_cache_size)
        self._components: tuple[frozenset[str], ...] = tuple(
            frozenset(str(n) for n in comp) for comp in nx.connected_components(graph)
        )
        self._laplacian: sparse.csc_matrix = self._build_weighted_laplacian()
        self._cache: OrderedDict[frozenset[str], SubsetOperator] = OrderedDict()
        self._cache_hits: int = 0

        # Precompute baseline full-sensor operator for observability comparison
        self._baseline_op = self.get_operator(self.all_sensors, min_sensors=1)

    @property
    def cache_hits(self) -> int:
        return self._cache_hits

    @property
    def cache_size(self) -> int:
        return len(self._cache)

    def _build_weighted_laplacian(self) -> sparse.csc_matrix:
        n = len(self.node_ids)
        rows: list[int] = []
        cols: list[int] = []
        vals: list[float] = []
        diag = np.zeros(n, dtype=np.float64)

        for u_raw, v_raw, data in self.graph.edges(data=True):
            u = str(u_raw)
            v = str(v_raw)
            if u == v or u not in self.node_to_idx or v not in self.node_to_idx:
                continue
            iu = self.node_to_idx[u]
            iv = self.node_to_idx[v]
            length = _edge_length_m(data)
            w = float(data.get("conductance", 1.0 / max(length, 1e-3)))
            if not np.isfinite(w) or w <= 0.0:
                w = 1.0 / max(length, 1e-3)
            rows.extend((iu, iv))
            cols.extend((iv, iu))
            vals.extend((-w, -w))
            diag[iu] += w
            diag[iv] += w

        for i in range(n):
            rows.append(i)
            cols.append(i)
            vals.append(diag[i])

        return sparse.csc_matrix((vals, (rows, cols)), shape=(n, n), dtype=np.float64)

    def _validate_active_sensors(
        self,
        active_sensors: Sequence[str],
        min_sensors: int,
    ) -> tuple[str, ...]:
        unknown = [s for s in active_sensors if s not in self.all_sensor_set]
        if unknown:
            raise ValueError(f"Unknown sensor IDs: {sorted(unknown)}")

        # Preserve canonical order from self.all_sensors
        active_set = frozenset(active_sensors)
        ordered_active = tuple(s for s in self.all_sensors if s in active_set)
        if len(ordered_active) < min_sensors:
            raise ValueError(
                f"Active sensor count {len(ordered_active)} is below minimum required {min_sensors}."
            )

        for comp in self._components:
            if not (comp & active_set):
                raise ValueError(
                    "Connected graph component has zero active sensors; harmonic solution is singular."
                )
        return ordered_active

    def get_operator(
        self,
        active_sensors: Sequence[str],
        min_sensors: int = 1,
    ) -> SubsetOperator:
        ordered_active = self._validate_active_sensors(active_sensors, min_sensors=min_sensors)
        key = frozenset(ordered_active)

        if key in self._cache:
            self._cache.move_to_end(key)
            self._cache_hits += 1
            return self._cache[key]

        n = len(self.node_ids)
        m = len(ordered_active)
        active_idx = np.array([self.node_to_idx[s] for s in ordered_active], dtype=np.int64)
        active_mask = np.zeros(n, dtype=bool)
        active_mask[active_idx] = True
        unknown_idx = np.flatnonzero(~active_mask)

        basis = np.zeros((n, m), dtype=np.float64)
        basis[active_idx, np.arange(m)] = 1.0

        if len(unknown_idx) > 0:
            l_uu = self._laplacian[unknown_idx, :][:, unknown_idx].tocsc()
            l_us = self._laplacian[unknown_idx, :][:, active_idx].toarray()
            lu = splu(l_uu)
            basis[unknown_idx, :] = lu.solve(-l_us)

        # Exact edge observability: an edge (u, v) is observable iff its harmonic sensitivity is non-zero
        obs_mask = np.zeros(len(self.edges), dtype=bool)
        for idx, (u, v, _) in enumerate(self.edges):
            iu = self.node_to_idx[u]
            iv = self.node_to_idx[v]
            diff = np.max(np.abs(basis[iu, :] - basis[iv, :]))
            obs_mask[idx] = bool(diff > self.observability_tol)

        dropped = tuple(s for s in self.all_sensors if s not in key)
        op = SubsetOperator(
            active_sensors=ordered_active,
            dropped_sensors=dropped,
            basis_matrix=basis,
            observable_edge_mask=obs_mask,
            observable_edge_count=int(np.sum(obs_mask)),
        )

        self._cache[key] = op
        while len(self._cache) > self.max_cache_size:
            self._cache.popitem(last=False)
        return op

    def interpolate_partial(
        self,
        sensor_values: Mapping[str, float],
        min_sensors: int = 1,
    ) -> tuple[np.ndarray, np.ndarray]:
        """Interpolate node values from any valid subset of active sensors."""
        if not sensor_values:
            raise ValueError("sensor_values must contain at least one sensor reading.")

        unknown = [s for s in sensor_values if s not in self.all_sensor_set]
        if unknown:
            raise ValueError(f"Unknown sensor IDs in sensor_values: {sorted(unknown)}")

        for sid, val in sensor_values.items():
            if not np.isfinite(float(val)):
                raise ValueError(f"Non-finite sensor value for '{sid}': {val}")

        op = self.get_operator(list(sensor_values.keys()), min_sensors=min_sensors)
        vec = np.array([float(sensor_values[s]) for s in op.active_sensors], dtype=np.float64)
        node_vals = op.basis_matrix @ vec
        return node_vals, op.observable_edge_mask.copy()

    def compute_observability_report(
        self,
        dropped_sensors: Iterable[str],
        min_sensors: int = 1,
    ) -> dict[str, Any]:
        """Quantify edge observability degradation when specific sensors are quarantined/offline."""
        dropped_list = sorted(set(str(s) for s in dropped_sensors))
        unknown = [s for s in dropped_list if s not in self.all_sensor_set]
        if unknown:
            raise ValueError(f"Unknown dropped sensor IDs: {unknown}")

        dropped_set = frozenset(dropped_list)
        active = [s for s in self.all_sensors if s not in dropped_set]
        op = self.get_operator(active, min_sensors=min_sensors)

        base_mask = self._baseline_op.observable_edge_mask
        curr_mask = op.observable_edge_mask
        newly_blind = sorted(
            self.edges[i][2]
            for i in range(len(self.edges))
            if bool(base_mask[i]) and not bool(curr_mask[i])
        )
        base_count = max(self._baseline_op.observable_edge_count, 1)
        ratio = round(op.observable_edge_count / base_count, 6)

        return {
            "total_sensors": len(self.all_sensors),
            "active_sensor_count": len(op.active_sensors),
            "dropped_sensor_count": len(op.dropped_sensors),
            "active_sensors": list(op.active_sensors),
            "dropped_sensors": list(op.dropped_sensors),
            "baseline_observable_edge_count": self._baseline_op.observable_edge_count,
            "observable_edge_count": op.observable_edge_count,
            "newly_blind_edge_count": len(newly_blind),
            "newly_blind_link_ids": newly_blind,
            "observability_ratio": ratio,
            "degraded_mode": len(op.dropped_sensors) > 0,
        }
