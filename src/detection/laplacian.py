"""Weighted Graph Harmonic (Laplacian) Interpolator from sparse pressure sensors to all nodes & edges."""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

import networkx as nx
import numpy as np
from scipy import sparse
from scipy.sparse.linalg import spsolve

from src.detection.resilience import DynamicLaplacianResilience


@dataclass(frozen=True)
class EdgeRecord:
    link_id: str
    u: str
    v: str
    length_m: float
    link_type: str


class GraphHarmonicInterpolator:
    """Linear harmonic interpolator solving L_UU r_U = -L_US r_S with conductance w = 1 / length_m.

    Boundary nodes are the observed pressure sensors S (Dirichlet conditions), giving exact
    recovery at sensors and automatic shift-invariance to uniform pressure offsets.
    """

    def __init__(
        self,
        graph: nx.Graph,
        sensor_nodes: Sequence[str],
        operator_norm_eps: float = 1e-8,
    ) -> None:
        if graph.number_of_nodes() == 0:
            raise ValueError("Cannot build GraphHarmonicInterpolator on an empty graph.")
        if operator_norm_eps <= 0.0:
            raise ValueError(f"operator_norm_eps must be positive, got {operator_norm_eps}")

        sensor_list = list(sensor_nodes)
        if not sensor_list:
            raise ValueError("sensor_nodes must not be empty.")
        if len(set(sensor_list)) != len(sensor_list):
            raise ValueError("sensor_nodes contains duplicate node IDs.")

        missing_sensors = [s for s in sensor_list if s not in graph.nodes]
        if missing_sensors:
            raise ValueError(f"Sensor nodes missing from network graph: {missing_sensors}")

        sensor_set = set(sensor_list)
        for comp_idx, component in enumerate(nx.connected_components(graph)):
            if not (component & sensor_set):
                raise ValueError(
                    f"Connected component {comp_idx} (size {len(component)}) contains zero sensors; "
                    "harmonic Laplacian system is singular."
                )

        self.graph = graph
        self._resilience: DynamicLaplacianResilience | None = None
        self.sensor_nodes: list[str] = sensor_list
        self.node_ids: list[str] = sorted(graph.nodes)
        self.node_to_idx: dict[str, int] = {nid: idx for idx, nid in enumerate(self.node_ids)}
        self.operator_norm_eps = float(operator_norm_eps)

        unmonitored_nodes = [nid for nid in self.node_ids if nid not in sensor_set]
        u_indices = [self.node_to_idx[nid] for nid in unmonitored_nodes]
        s_indices = [self.node_to_idx[nid] for nid in self.sensor_nodes]

        n_nodes = len(self.node_ids)
        n_sensors = len(self.sensor_nodes)

        rows: list[int] = []
        cols: list[int] = []
        vals: list[float] = []
        deg = np.zeros(n_nodes, dtype=np.float64)

        edges: list[EdgeRecord] = []
        for u, v, attrs in graph.edges(data=True):
            length_m = float(attrs["length_m"])
            if length_m <= 0.0:
                raise ValueError(f"Edge ({u}, {v}) has non-positive length_m={length_m}")
            w = 1.0 / length_m
            iu = self.node_to_idx[u]
            iv = self.node_to_idx[v]
            rows.extend([iu, iv])
            cols.extend([iv, iu])
            vals.extend([-w, -w])
            deg[iu] += w
            deg[iv] += w
            edges.append(
                EdgeRecord(
                    link_id=str(attrs["link_id"]),
                    u=str(u),
                    v=str(v),
                    length_m=length_m,
                    link_type=str(attrs.get("link_type", "pipe")),
                )
            )

        rows.extend(range(n_nodes))
        cols.extend(range(n_nodes))
        vals.extend(deg.tolist())

        laplacian = sparse.csc_matrix((vals, (rows, cols)), shape=(n_nodes, n_nodes), dtype=np.float64)

        w_full = np.zeros((n_nodes, n_sensors), dtype=np.float64)
        for j, s_idx in enumerate(s_indices):
            w_full[s_idx, j] = 1.0

        if u_indices:
            l_uu = laplacian[u_indices, :][:, u_indices].tocsc()
            rhs = -laplacian[u_indices, :][:, s_indices].toarray()
            solved = spsolve(l_uu, rhs)
            w_u = np.asarray(solved, dtype=np.float64).reshape(len(u_indices), n_sensors)
            w_full[u_indices, :] = w_u

        self.node_operator: np.ndarray = w_full.astype(np.float64)  # (N, S)

        # Deterministic edge ordering sorted by link_id
        self.edges: list[EdgeRecord] = sorted(edges, key=lambda rec: rec.link_id)
        self.edge_ids: list[str] = [rec.link_id for rec in self.edges]

        a_edge = np.empty((len(self.edges), n_sensors), dtype=np.float64)
        m_edge = np.empty((len(self.edges), n_sensors), dtype=np.float64)
        for e_idx, rec in enumerate(self.edges):
            iu = self.node_to_idx[rec.u]
            iv = self.node_to_idx[rec.v]
            a_edge[e_idx, :] = self.node_operator[iv, :] - self.node_operator[iu, :]
            m_edge[e_idx, :] = 0.5 * (self.node_operator[iv, :] + self.node_operator[iu, :])

        self.edge_operator: np.ndarray = a_edge  # (E, S)
        self.edge_midpoint_operator: np.ndarray = m_edge  # (E, S)
        self.edge_operator_norms: np.ndarray = np.linalg.norm(self.edge_operator, axis=1)
        self.observable_edge_mask: np.ndarray = self.edge_operator_norms > self.operator_norm_eps

    @property
    def num_nodes(self) -> int:
        return len(self.node_ids)

    @property
    def num_edges(self) -> int:
        return len(self.edges)

    @property
    def num_observable_edges(self) -> int:
        return int(np.sum(self.observable_edge_mask))

    @property
    def num_unobservable_edges(self) -> int:
        return int(self.num_edges - self.num_observable_edges)

    def reconstruct_nodes(self, sensor_residuals: np.ndarray) -> np.ndarray:
        """Reconstruct residuals at all nodes from sensor residuals of shape (S,) or (T, S)."""
        arr = np.asarray(sensor_residuals, dtype=np.float64)
        if arr.ndim == 1:
            if arr.shape[0] != len(self.sensor_nodes):
                raise ValueError(f"Expected {len(self.sensor_nodes)} sensors, got {arr.shape[0]}")
            return (self.node_operator @ arr).astype(np.float32)
        if arr.ndim == 2:
            if arr.shape[1] != len(self.sensor_nodes):
                raise ValueError(f"Expected {len(self.sensor_nodes)} sensors, got {arr.shape[1]}")
            return (arr @ self.node_operator.T).astype(np.float32)
        raise ValueError(f"sensor_residuals must be 1D or 2D, got shape {arr.shape}")

    def compute_edge_residuals(self, sensor_residuals: np.ndarray) -> np.ndarray:
        """Compute edge residuals r_uv = r_v - r_u directly via A_edge for shape (S,) or (T, S)."""
        arr = np.asarray(sensor_residuals, dtype=np.float64)
        if arr.ndim == 1:
            if arr.shape[0] != len(self.sensor_nodes):
                raise ValueError(f"Expected {len(self.sensor_nodes)} sensors, got {arr.shape[0]}")
            return (self.edge_operator @ arr).astype(np.float32)
        if arr.ndim == 2:
            if arr.shape[1] != len(self.sensor_nodes):
                raise ValueError(f"Expected {len(self.sensor_nodes)} sensors, got {arr.shape[1]}")
            return (arr @ self.edge_operator.T).astype(np.float32)
        raise ValueError(f"sensor_residuals must be 1D or 2D, got shape {arr.shape}")

    @property
    def sensor_ids(self) -> list[str]:
        return self.sensor_nodes

    def _get_resilience(self) -> DynamicLaplacianResilience:
        if self._resilience is None:
            self._resilience = DynamicLaplacianResilience(
                graph=self.graph,
                all_sensor_ids=self.sensor_nodes,
                node_order=self.node_ids,
                edge_order=[(rec.u, rec.v, rec.link_id) for rec in self.edges],
            )
        return self._resilience

    def interpolate_partial(
        self,
        sensor_values: Mapping[str, float],
        min_sensors: int = 1,
    ) -> tuple[np.ndarray, np.ndarray]:
        """Harmonic interpolation from any valid subset of active sensors."""
        return self._get_resilience().interpolate_partial(
            sensor_values=sensor_values,
            min_sensors=min_sensors,
        )

    def compute_observability_report(
        self,
        dropped_sensors: Iterable[str],
        min_sensors: int = 1,
    ) -> dict[str, Any]:
        """Report edge observability impact when sensors are offline or quarantined."""
        return self._get_resilience().compute_observability_report(
            dropped_sensors=dropped_sensors,
            min_sensors=min_sensors,
        )


HarmonicInterpolator = GraphHarmonicInterpolator
