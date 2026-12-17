"""Valve isolation solver (blast radius & bridge analysis) and Torricelli NRW loss estimator."""

from __future__ import annotations

from collections import deque
from dataclasses import asdict, dataclass
import math
from typing import Any, Mapping

import networkx as nx

GRAVITY_M_S2 = 9.81
WATER_SOURCE_TYPES = frozenset({"reservoir", "tank"})


def _node_type(data: Mapping[str, Any]) -> str:
    return str(data.get("node_type", data.get("type", "junction"))).lower()


def _edge_length_m(data: Mapping[str, Any]) -> float:
    for key in ("length_m", "weight", "length"):
        if key in data and data[key] is not None:
            val = float(data[key])
            if math.isfinite(val) and val > 0.0:
                return val
    return 0.0


def _edge_link_id(u: str, v: str, data: Mapping[str, Any]) -> str:
    raw = data.get("link_id") or data.get("id")
    return str(raw) if raw is not None else f"{u}-{v}"


@dataclass(frozen=True)
class ValveIsolationPlan:
    target_link_id: str
    target_endpoints: tuple[str, str]
    target_pipe_length_m: float
    shutoff_junctions: list[str]
    nearby_network_valves: list[str]
    closed_adjacent_link_ids: list[str]
    is_hydraulic_bridge: bool
    bridge_downstream_junction_count: int
    affected_junction_ids: list[str]
    affected_junction_count: int
    isolated_pipe_length_m: float
    percent_network_affected: float

    def to_dict(self) -> dict[str, Any]:
        payload = asdict(self)
        payload["target_endpoints"] = list(self.target_endpoints)
        return payload


@dataclass(frozen=True)
class NRWLossEstimate:
    pressure_head_m: float
    leak_diameter_mm: float
    discharge_coeff: float
    elapsed_hours: float
    tariff_inr_per_m3: float
    flow_rate_m3_per_hr: float
    flow_rate_l_per_min: float
    estimated_volume_lost_m3: float
    estimated_volume_lost_liters: float
    estimated_cost_per_hr_inr: float
    estimated_total_cost_inr: float

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def estimate_nrw_loss(
    pressure_head_m: float,
    leak_diameter_mm: float = 20.0,
    discharge_coeff: float = 0.75,
    elapsed_hours: float = 1.0,
    tariff_inr_per_m3: float = 25.0,
) -> NRWLossEstimate:
    """Estimate Non-Revenue Water (NRW) loss and INR cost using Torricelli's orifice law."""
    vals = {
        "pressure_head_m": pressure_head_m,
        "leak_diameter_mm": leak_diameter_mm,
        "discharge_coeff": discharge_coeff,
        "elapsed_hours": elapsed_hours,
        "tariff_inr_per_m3": tariff_inr_per_m3,
    }
    for name, value in vals.items():
        if not math.isfinite(float(value)):
            raise ValueError(f"{name} must be finite, got {value}")

    if leak_diameter_mm <= 0.0:
        raise ValueError(f"leak_diameter_mm must be > 0, got {leak_diameter_mm}")
    if discharge_coeff <= 0.0:
        raise ValueError(f"discharge_coeff must be > 0, got {discharge_coeff}")
    if elapsed_hours < 0.0:
        raise ValueError(f"elapsed_hours must be >= 0, got {elapsed_hours}")
    if tariff_inr_per_m3 <= 0.0:
        raise ValueError(f"tariff_inr_per_m3 must be > 0, got {tariff_inr_per_m3}")

    effective_head = max(0.0, float(pressure_head_m))
    radius_m = float(leak_diameter_mm) / 2000.0
    area_m2 = math.pi * (radius_m ** 2)
    q_m3_s = float(discharge_coeff) * area_m2 * math.sqrt(2.0 * GRAVITY_M_S2 * effective_head)

    flow_m3_hr = q_m3_s * 3600.0
    flow_l_min = q_m3_s * 60000.0
    vol_m3 = flow_m3_hr * float(elapsed_hours)
    vol_l = vol_m3 * 1000.0
    cost_hr = flow_m3_hr * float(tariff_inr_per_m3)
    cost_total = vol_m3 * float(tariff_inr_per_m3)

    return NRWLossEstimate(
        pressure_head_m=round(float(pressure_head_m), 4),
        leak_diameter_mm=round(float(leak_diameter_mm), 4),
        discharge_coeff=round(float(discharge_coeff), 4),
        elapsed_hours=round(float(elapsed_hours), 4),
        tariff_inr_per_m3=round(float(tariff_inr_per_m3), 4),
        flow_rate_m3_per_hr=round(flow_m3_hr, 4),
        flow_rate_l_per_min=round(flow_l_min, 4),
        estimated_volume_lost_m3=round(vol_m3, 4),
        estimated_volume_lost_liters=round(vol_l, 2),
        estimated_cost_per_hr_inr=round(cost_hr, 2),
        estimated_total_cost_inr=round(cost_total, 2),
    )


class ValveIsolationSolver:
    """Computes minimum shutoff boundaries, hydraulic bridges, and blast radius on a pipe graph."""

    def __init__(self, graph: nx.Graph) -> None:
        self.graph = graph
        self.source_nodes: frozenset[str] = frozenset(
            str(n) for n, d in graph.nodes(data=True) if _node_type(d) in WATER_SOURCE_TYPES
        )
        if not self.source_nodes:
            raise ValueError(
                "Graph must contain at least one water source node (reservoir or tank)."
            )

        self.junction_nodes: frozenset[str] = frozenset(
            str(n) for n, d in graph.nodes(data=True) if str(n) not in self.source_nodes
        )

        self._link_index: dict[str, tuple[str, str, dict[str, Any]]] = {}
        for u_raw, v_raw, data in graph.edges(data=True):
            u = str(u_raw)
            v = str(v_raw)
            lid = _edge_link_id(u, v, data)
            self._link_index[lid] = (u, v, dict(data))

    def _reachable_from_sources(
        self,
        *,
        blocked_nodes: frozenset[str] = frozenset(),
        skip_link_id: str | None = None,
    ) -> set[str]:
        visited: set[str] = set()
        queue: deque[str] = deque()

        for src in self.source_nodes:
            if src not in blocked_nodes:
                visited.add(src)
                queue.append(src)

        while queue:
            curr = queue.popleft()
            for nbr_raw, data in self.graph[curr].items():
                nbr = str(nbr_raw)
                if nbr in visited or nbr in blocked_nodes:
                    continue
                if skip_link_id is not None and _edge_link_id(curr, nbr, data) == skip_link_id:
                    continue
                visited.add(nbr)
                queue.append(nbr)
        return visited

    def _find_nearby_valves(self, seeds: tuple[str, str], max_hops: int = 2) -> list[str]:
        seen_nodes: set[str] = set(seeds)
        frontier: deque[tuple[str, int]] = deque((n, 0) for n in seeds)
        valves: set[str] = set()

        while frontier:
            curr, depth = frontier.popleft()
            if depth >= max_hops:
                continue
            for nbr_raw, data in self.graph[curr].items():
                nbr = str(nbr_raw)
                if str(data.get("link_type", "")).lower() == "valve":
                    valves.add(_edge_link_id(curr, nbr, data))
                if nbr not in seen_nodes:
                    seen_nodes.add(nbr)
                    frontier.append((nbr, depth + 1))
        return sorted(valves)

    def compute_isolation_plan(self, link_id: str) -> ValveIsolationPlan:
        if link_id not in self._link_index:
            raise KeyError(f"Unknown link_id: '{link_id}'")

        u, v, target_data = self._link_index[link_id]
        target_length = _edge_length_m(target_data)

        # Pass 1: Hydraulic bridge check (remove ONLY target_link_id)
        bridge_reachable = self._reachable_from_sources(skip_link_id=link_id)
        bridge_disconnected = self.junction_nodes - bridge_reachable

        # Pass 2: Shutoff isolation (close boundary junctions around target pipe)
        shutoff_junctions = sorted(n for n in (u, v) if n not in self.source_nodes)
        shutoff_set = frozenset(shutoff_junctions)

        closed_adjacent: set[str] = set()
        for junc in shutoff_junctions:
            for nbr_raw, data in self.graph[junc].items():
                lid = _edge_link_id(junc, str(nbr_raw), data)
                if lid != link_id:
                    closed_adjacent.add(lid)

        post_shutoff_reachable = self._reachable_from_sources(
            blocked_nodes=shutoff_set,
            skip_link_id=link_id,
        )
        affected_junctions = sorted(self.junction_nodes - post_shutoff_reachable)

        # Total isolated pipe length: target pipe + any pipe whose endpoints are both cut off from supply
        isolated_length = target_length
        for lid, (eu, ev, edata) in self._link_index.items():
            if lid == link_id:
                continue
            if eu not in post_shutoff_reachable and ev not in post_shutoff_reachable:
                isolated_length += _edge_length_m(edata)

        total_junctions = max(len(self.junction_nodes), 1)
        pct_affected = round((len(affected_junctions) / total_junctions) * 100.0, 2)

        return ValveIsolationPlan(
            target_link_id=link_id,
            target_endpoints=(u, v),
            target_pipe_length_m=round(target_length, 2),
            shutoff_junctions=shutoff_junctions,
            nearby_network_valves=self._find_nearby_valves((u, v), max_hops=2),
            closed_adjacent_link_ids=sorted(closed_adjacent),
            is_hydraulic_bridge=len(bridge_disconnected) > 0,
            bridge_downstream_junction_count=len(bridge_disconnected),
            affected_junction_ids=affected_junctions,
            affected_junction_count=len(affected_junctions),
            isolated_pipe_length_m=round(isolated_length, 2),
            percent_network_affected=pct_affected,
        )

    def analyze_leak_impact(
        self,
        link_id: str,
        *,
        pressure_head_m: float = 40.0,
        leak_diameter_mm: float = 20.0,
        discharge_coeff: float = 0.75,
        elapsed_hours: float = 1.0,
        tariff_inr_per_m3: float = 25.0,
    ) -> dict[str, Any]:
        plan = self.compute_isolation_plan(link_id)
        nrw = estimate_nrw_loss(
            pressure_head_m=pressure_head_m,
            leak_diameter_mm=leak_diameter_mm,
            discharge_coeff=discharge_coeff,
            elapsed_hours=elapsed_hours,
            tariff_inr_per_m3=tariff_inr_per_m3,
        )
        return {
            "isolation": plan.to_dict(),
            "nrw_loss": nrw.to_dict(),
        }
