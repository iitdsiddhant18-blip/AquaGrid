"""Dijkstra shortest-path repair-dispatch routing engine for AquaGrid."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

import networkx as nx


@dataclass(frozen=True)
class DispatchRoute:
    """Immutable shortest-path dispatch plan from a repair depot to a flagged leak pipe or node."""

    depot_node_id: str
    target_link_id: str | None
    target_endpoints: tuple[str, str] | None
    arrival_node_id: str
    node_path: tuple[str, ...]
    edge_path: tuple[str, ...]
    coordinates: tuple[tuple[float, float], ...]
    target_midpoint_xy: tuple[float, float]
    hop_count: int
    distance_to_endpoint_m: float
    pipe_length_m: float
    total_distance_m: float
    crew_speed_kmh: float
    estimated_travel_minutes: float

    def to_dict(self) -> dict[str, Any]:
        """Serialize route into a JSON-friendly dictionary for APIs and the Canvas dashboard."""
        return {
            "depot_node_id": self.depot_node_id,
            "target_link_id": self.target_link_id,
            "target_endpoints": list(self.target_endpoints) if self.target_endpoints else None,
            "arrival_node_id": self.arrival_node_id,
            "node_path": list(self.node_path),
            "edge_path": list(self.edge_path),
            "coordinates": [[round(x, 3), round(y, 3)] for x, y in self.coordinates],
            "target_midpoint_xy": [
                round(self.target_midpoint_xy[0], 3),
                round(self.target_midpoint_xy[1], 3),
            ],
            "hop_count": self.hop_count,
            "distance_to_endpoint_m": round(self.distance_to_endpoint_m, 3),
            "pipe_length_m": round(self.pipe_length_m, 3),
            "total_distance_m": round(self.total_distance_m, 3),
            "crew_speed_kmh": round(self.crew_speed_kmh, 3),
            "estimated_travel_minutes": round(self.estimated_travel_minutes, 3),
        }


class RepairDispatchRouter:
    """Weighted Dijkstra shortest-path router from a repair depot to any flagged pipe or junction."""

    def __init__(
        self,
        graph: nx.Graph,
        default_depot_node_id: str,
        crew_speed_kmh: float,
    ) -> None:
        if graph.number_of_nodes() == 0 or graph.number_of_edges() == 0:
            raise ValueError("Cannot build RepairDispatchRouter on an empty graph.")
        if crew_speed_kmh <= 0.0:
            raise ValueError(f"crew_speed_kmh must be > 0, got {crew_speed_kmh}")
        if default_depot_node_id not in graph.nodes:
            raise KeyError(
                f"Default repair depot node '{default_depot_node_id}' does not exist in graph."
            )

        link_info: dict[str, tuple[str, str, float]] = {}
        for u, v, attrs in graph.edges(data=True):
            length_m = float(attrs.get("length_m", 0.0))
            if length_m <= 0.0:
                raise ValueError(
                    f"Edge ({u}, {v}) has non-positive length_m={length_m}; "
                    "Dijkstra routing requires strictly positive edge weights."
                )
            primary_id = str(attrs["link_id"])
            link_info[primary_id] = (str(u), str(v), length_m)
            for alt_id in attrs.get("parallel_link_ids", []):
                link_info.setdefault(str(alt_id), (str(u), str(v), length_m))

        self.graph = graph
        self.default_depot_node_id = str(default_depot_node_id)
        self.crew_speed_kmh = float(crew_speed_kmh)
        self._link_info = link_info
        self._dijkstra_cache: dict[str, tuple[dict[str, float], dict[str, list[str]]]] = {}

    def _get_tree(self, depot_node_id: str) -> tuple[dict[str, float], dict[str, list[str]]]:
        if depot_node_id not in self.graph.nodes:
            raise KeyError(f"Repair depot node '{depot_node_id}' does not exist in graph.")
        cached = self._dijkstra_cache.get(depot_node_id)
        if cached is None:
            dists, paths = nx.single_source_dijkstra(
                self.graph, source=depot_node_id, weight="length_m"
            )
            cached = (
                {str(k): float(v) for k, v in dists.items()},
                {str(k): [str(n) for n in p] for k, p in paths.items()},
            )
            self._dijkstra_cache[depot_node_id] = cached
        return cached

    def _node_xy(self, node_id: str) -> tuple[float, float]:
        attrs = self.graph.nodes[node_id]
        return (float(attrs.get("x", 0.0)), float(attrs.get("y", 0.0)))

    def _travel_minutes(self, distance_m: float, speed_kmh: float) -> float:
        meters_per_minute = (speed_kmh * 1000.0) / 60.0
        return distance_m / meters_per_minute

    def _edge_path_from_nodes(self, node_path: Sequence[str]) -> tuple[str, ...]:
        edges: list[str] = []
        for u, v in zip(node_path[:-1], node_path[1:]):
            edges.append(str(self.graph[u][v]["link_id"]))
        return tuple(edges)

    def route_to_node(
        self,
        target_node_id: str,
        depot_node_id: str | None = None,
        crew_speed_kmh: float | None = None,
    ) -> DispatchRoute:
        """Compute the shortest weighted path from depot_node_id to target_node_id."""
        depot = self.default_depot_node_id if depot_node_id is None else str(depot_node_id)
        speed = self.crew_speed_kmh if crew_speed_kmh is None else float(crew_speed_kmh)
        if speed <= 0.0:
            raise ValueError(f"crew_speed_kmh must be > 0, got {speed}")
        if target_node_id not in self.graph.nodes:
            raise KeyError(f"Target node '{target_node_id}' does not exist in graph.")

        dists, paths = self._get_tree(depot)
        if target_node_id not in dists:
            raise ValueError(
                f"Target node '{target_node_id}' is unreachable from depot '{depot}'."
            )

        node_path = tuple(paths[target_node_id])
        edge_path = self._edge_path_from_nodes(node_path)
        coords = tuple(self._node_xy(nid) for nid in node_path)
        dist_m = float(dists[target_node_id])

        return DispatchRoute(
            depot_node_id=depot,
            target_link_id=None,
            target_endpoints=None,
            arrival_node_id=str(target_node_id),
            node_path=node_path,
            edge_path=edge_path,
            coordinates=coords,
            target_midpoint_xy=self._node_xy(target_node_id),
            hop_count=len(edge_path),
            distance_to_endpoint_m=dist_m,
            pipe_length_m=0.0,
            total_distance_m=dist_m,
            crew_speed_kmh=speed,
            estimated_travel_minutes=self._travel_minutes(dist_m, speed),
        )

    def route_to_link(
        self,
        target_link_id: str,
        depot_node_id: str | None = None,
        crew_speed_kmh: float | None = None,
    ) -> DispatchRoute:
        """Compute the shortest weighted path from depot to the closer endpoint of target_link_id."""
        depot = self.default_depot_node_id if depot_node_id is None else str(depot_node_id)
        speed = self.crew_speed_kmh if crew_speed_kmh is None else float(crew_speed_kmh)
        if speed <= 0.0:
            raise ValueError(f"crew_speed_kmh must be > 0, got {speed}")
        if target_link_id not in self._link_info:
            raise KeyError(f"Target link '{target_link_id}' does not exist in graph.")

        u, v, pipe_len_m = self._link_info[target_link_id]
        dists, paths = self._get_tree(depot)

        candidates: list[tuple[float, str]] = []
        if u in dists:
            candidates.append((dists[u], u))
        if v in dists:
            candidates.append((dists[v], v))

        if not candidates:
            raise ValueError(
                f"Target link '{target_link_id}' (endpoints {u}, {v}) is unreachable from depot '{depot}'."
            )

        candidates.sort(key=lambda item: (item[0], item[1]))
        dist_to_endpoint_m, arrival_node = candidates[0]

        node_path = tuple(paths[arrival_node])
        edge_path = self._edge_path_from_nodes(node_path)
        coords = tuple(self._node_xy(nid) for nid in node_path)

        ux, uy = self._node_xy(u)
        vx, vy = self._node_xy(v)
        midpoint_xy = (0.5 * (ux + vx), 0.5 * (uy + vy))

        total_dist_m = float(dist_to_endpoint_m + 0.5 * pipe_len_m)

        return DispatchRoute(
            depot_node_id=depot,
            target_link_id=str(target_link_id),
            target_endpoints=(u, v),
            arrival_node_id=arrival_node,
            node_path=node_path,
            edge_path=edge_path,
            coordinates=coords,
            target_midpoint_xy=midpoint_xy,
            hop_count=len(edge_path),
            distance_to_endpoint_m=float(dist_to_endpoint_m),
            pipe_length_m=float(pipe_len_m),
            total_distance_m=total_dist_m,
            crew_speed_kmh=speed,
            estimated_travel_minutes=self._travel_minutes(total_dist_m, speed),
        )

    def route_batch(
        self,
        target_link_ids: Sequence[str],
        depot_node_id: str | None = None,
        crew_speed_kmh: float | None = None,
    ) -> list[DispatchRoute]:
        """Compute shortest repair routes for an ordered sequence of flagged link IDs."""
        return [
            self.route_to_link(link_id, depot_node_id=depot_node_id, crew_speed_kmh=crew_speed_kmh)
            for link_id in target_link_ids
        ]
