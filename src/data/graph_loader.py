"""Build a weighted NetworkX graph from an EPANET .inp file and run Day-1 WNTR checks."""

from __future__ import annotations

import math
import tempfile
import time
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import networkx as nx
import numpy as np
import wntr

from src.config import ensure_not_forbidden_model, get_settings


def validate_inp_path(
    inp_path: Path,
    forbidden_patterns: Sequence[str] | None = None,
) -> Path:
    """Validate that the EPANET .inp path is permitted (not a forbidden ground-truth file) and exists."""
    patterns = (
        list(forbidden_patterns)
        if forbidden_patterns is not None
        else get_settings().forbidden_patterns_list
    )
    path = Path(inp_path)
    ensure_not_forbidden_model(path, patterns)
    if not path.is_file():
        raise FileNotFoundError(f"EPANET input file not found: {path}")
    return path


def load_network_graph(
    inp_path: Path,
    min_non_pipe_length_m: float | None = None,
    forbidden_patterns: Sequence[str] | None = None,
) -> tuple[nx.Graph, dict[str, Any]]:
    """Parse an EPANET .inp file into an undirected weighted NetworkX graph.

    Nodes store: node_type ('junction'|'reservoir'|'tank'), x, y, elevation_m.
    Edges store: link_id, link_type ('pipe'|'pump'|'valve'), length_m (>0),
                 diameter_m, and parallel_link_ids.
    """
    valid_path = validate_inp_path(inp_path, forbidden_patterns=forbidden_patterns)
    min_len = (
        float(min_non_pipe_length_m)
        if min_non_pipe_length_m is not None
        else get_settings().min_non_pipe_link_length_m
    )
    if min_len <= 0.0:
        raise ValueError(f"min_non_pipe_length_m must be positive, got {min_len}")

    wn = wntr.network.WaterNetworkModel(str(valid_path))

    graph = nx.Graph()
    node_counts: dict[str, int] = {}
    link_counts: dict[str, int] = {}

    for node_name, node in wn.nodes():
        node_type = str(node.node_type).lower()
        node_counts[node_type] = node_counts.get(node_type, 0) + 1
        coords = getattr(node, "coordinates", (0.0, 0.0)) or (0.0, 0.0)
        elevation = float(getattr(node, "elevation", 0.0) or 0.0)
        graph.add_node(
            node_name,
            node_type=node_type,
            x=float(coords[0]),
            y=float(coords[1]),
            elevation_m=elevation,
        )

    total_pipe_length_m = 0.0
    parallel_edges: list[tuple[str, str, str]] = []
    link_to_edge: dict[str, tuple[str, str]] = {}

    for link_name, link in wn.links():
        link_type = str(link.link_type).lower()
        link_counts[link_type] = link_counts.get(link_type, 0) + 1

        u = link.start_node_name
        v = link.end_node_name
        link_to_edge[link_name] = (u, v)

        raw_length = getattr(link, "length", None)
        if raw_length is not None and float(raw_length) > 0.0:
            length_m = float(raw_length)
        else:
            ux, uy = graph.nodes[u]["x"], graph.nodes[u]["y"]
            vx, vy = graph.nodes[v]["x"], graph.nodes[v]["y"]
            length_m = max(math.hypot(ux - vx, uy - vy), min_len)

        diameter_m = float(getattr(link, "diameter", 0.0) or 0.0)
        if link_type == "pipe":
            total_pipe_length_m += length_m

        if graph.has_edge(u, v):
            parallel_edges.append((link_name, u, v))
            graph[u][v]["parallel_link_ids"].append(link_name)
            if length_m < graph[u][v]["length_m"]:
                graph[u][v]["length_m"] = length_m
        else:
            graph.add_edge(
                u,
                v,
                link_id=link_name,
                link_type=link_type,
                length_m=length_m,
                diameter_m=diameter_m,
                parallel_link_ids=[link_name],
            )

    metadata: dict[str, Any] = {
        "inp_file": valid_path.name,
        "num_nodes": graph.number_of_nodes(),
        "num_edges": graph.number_of_edges(),
        "node_counts": node_counts,
        "link_counts": link_counts,
        "total_links_in_inp": sum(link_counts.values()),
        "parallel_edges_count": len(parallel_edges),
        "parallel_edges": parallel_edges,
        "total_pipe_length_km": round(total_pipe_length_m / 1000.0, 4),
        "is_connected": nx.is_connected(graph),
        "connected_components": nx.number_connected_components(graph),
        "link_to_edge": link_to_edge,
    }
    return graph, metadata


def run_wntr_sanity_check(
    inp_path: Path,
    duration_hours: int | None = None,
    forbidden_patterns: Sequence[str] | None = None,
) -> dict[str, Any]:
    """Run a short WNTR EpanetSimulator check in a temp directory to verify simulation health."""
    valid_path = validate_inp_path(inp_path, forbidden_patterns=forbidden_patterns)
    hours = (
        int(duration_hours)
        if duration_hours is not None
        else get_settings().wntr_sanity_check_hours
    )
    if hours <= 0:
        raise ValueError(f"duration_hours must be positive, got {hours}")

    wn = wntr.network.WaterNetworkModel(str(valid_path))

    original_options = {
        "duration_s": wn.options.time.duration,
        "hydraulic_timestep_s": wn.options.time.hydraulic_timestep,
        "report_timestep_s": wn.options.time.report_timestep,
        "demand_model": wn.options.hydraulic.demand_model,
    }

    wn.options.time.duration = hours * 3600
    t0 = time.perf_counter()
    with tempfile.TemporaryDirectory(prefix="aquagrid_wntr_") as tmpdir:
        prefix = str(Path(tmpdir) / "ltown_check")
        sim = wntr.sim.EpanetSimulator(wn)
        results = sim.run_sim(file_prefix=prefix)
    elapsed_s = time.perf_counter() - t0

    pressures = results.node["pressure"]
    values = pressures.to_numpy(dtype=float)
    return {
        "status": "OK",
        "wntr_version": getattr(wntr, "__version__", "unknown"),
        "original_options": original_options,
        "simulated_hours": hours,
        "pressure_shape": tuple(pressures.shape),
        "nan_count": int(pressures.isna().sum().sum()),
        "all_finite": bool(np.isfinite(values).all()),
        "min_pressure_m": round(float(np.nanmin(values)), 4),
        "max_pressure_m": round(float(np.nanmax(values)), 4),
        "mean_pressure_m": round(float(np.nanmean(values)), 4),
        "elapsed_seconds": round(elapsed_s, 3),
    }
