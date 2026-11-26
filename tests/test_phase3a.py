"""Verification tests for Phase 3a: weighted Dijkstra repair-dispatch routing & L-Town verification."""

from __future__ import annotations

import json

import networkx as nx
import pandas as pd
import pytest

from src.config import get_settings
from src.data.graph_loader import load_network_graph
from src.routing.dijkstra import RepairDispatchRouter


def _make_weighted_test_graph() -> nx.Graph:
    """Graph where 1-hop direct link (n0->n2 = 500m) is LONGER than 2-hop path (n0->n1->n2 = 200m)."""
    g = nx.Graph()
    g.add_node("n0", node_type="junction", x=0.0, y=0.0, elevation_m=0.0)
    g.add_node("n1", node_type="junction", x=100.0, y=50.0, elevation_m=0.0)
    g.add_node("n2", node_type="junction", x=200.0, y=0.0, elevation_m=0.0)
    g.add_node("n3", node_type="junction", x=300.0, y=0.0, elevation_m=0.0)

    g.add_edge("n0", "n2", link_id="p_long", link_type="pipe", length_m=500.0)
    g.add_edge("n0", "n1", link_id="p_a", link_type="pipe", length_m=100.0)
    g.add_edge("n1", "n2", link_id="p_b", link_type="pipe", length_m=100.0)
    g.add_edge("n2", "n3", link_id="p_target", link_type="pipe", length_m=80.0)
    return g


def test_dijkstra_picks_shorter_weighted_path_over_fewer_hops() -> None:
    """Prove router optimizes weighted length_m (200m, 2 hops) rather than unweighted BFS (500m, 1 hop)."""
    g = _make_weighted_test_graph()
    router = RepairDispatchRouter(g, default_depot_node_id="n0", crew_speed_kmh=30.0)

    route = router.route_to_node("n2")
    assert route.node_path == ("n0", "n1", "n2")
    assert route.edge_path == ("p_a", "p_b")
    assert route.hop_count == 2
    assert route.total_distance_m == pytest.approx(200.0)
    # 30 km/h = 500 m/min -> 200 m = 0.4 min
    assert route.estimated_travel_minutes == pytest.approx(0.4)


def test_route_to_link_selects_closer_endpoint_and_computes_exact_midpoint_and_eta() -> None:
    """Verify closer endpoint selection, coordinates polyline, midpoint, and travel ETA."""
    g = _make_weighted_test_graph()
    router = RepairDispatchRouter(g, default_depot_node_id="n0", crew_speed_kmh=30.0)

    # p_target connects n2 (200m) and n3 (280m), length 80m -> must arrive at n2 + 40m = 240m
    route = router.route_to_link("p_target")
    assert route.target_link_id == "p_target"
    assert route.arrival_node_id == "n2"
    assert route.node_path == ("n0", "n1", "n2")
    assert route.edge_path == ("p_a", "p_b")
    assert route.coordinates == ((0.0, 0.0), (100.0, 50.0), (200.0, 0.0))
    assert route.target_midpoint_xy == (250.0, 0.0)
    assert route.distance_to_endpoint_m == pytest.approx(200.0)
    assert route.pipe_length_m == pytest.approx(80.0)
    assert route.total_distance_m == pytest.approx(240.0)
    # 240 m at 500 m/min = 0.48 min
    assert route.estimated_travel_minutes == pytest.approx(0.48)


def test_route_to_link_incident_to_depot_has_zero_endpoint_distance() -> None:
    """Boundary check: leaking pipe directly connected to depot yields 0 hops and half-pipe distance."""
    g = _make_weighted_test_graph()
    router = RepairDispatchRouter(g, default_depot_node_id="n0", crew_speed_kmh=30.0)

    route = router.route_to_link("p_a")
    assert route.arrival_node_id == "n0"
    assert route.node_path == ("n0",)
    assert route.edge_path == ()
    assert route.hop_count == 0
    assert route.distance_to_endpoint_m == pytest.approx(0.0)
    assert route.total_distance_m == pytest.approx(50.0)


def test_router_supports_custom_depot_override_and_batch_routing() -> None:
    """Verify runtime depot override chooses n3 as closer endpoint for p_target from depot n3."""
    g = _make_weighted_test_graph()
    router = RepairDispatchRouter(g, default_depot_node_id="n0", crew_speed_kmh=30.0)

    routes = router.route_batch(["p_target", "p_b"], depot_node_id="n3", crew_speed_kmh=60.0)
    assert len(routes) == 2
    assert routes[0].depot_node_id == "n3"
    assert routes[0].arrival_node_id == "n3"
    assert routes[0].distance_to_endpoint_m == pytest.approx(0.0)
    assert routes[0].total_distance_m == pytest.approx(40.0)
    # 60 km/h = 1000 m/min -> 40 m = 0.04 min
    assert routes[0].estimated_travel_minutes == pytest.approx(0.04)

    # p_b connects n1 (180m from n3) and n2 (80m from n3) -> arrive at n2
    assert routes[1].arrival_node_id == "n2"
    assert routes[1].node_path == ("n3", "n2")
    assert routes[1].distance_to_endpoint_m == pytest.approx(80.0)


def test_router_rejects_unknown_depot_and_unknown_link() -> None:
    """Deliberately pass unknown depot, link, and node IDs and confirm clean KeyError rejections."""
    g = _make_weighted_test_graph()
    with pytest.raises(KeyError, match="does not exist"):
        RepairDispatchRouter(g, default_depot_node_id="n_missing", crew_speed_kmh=30.0)

    router = RepairDispatchRouter(g, default_depot_node_id="n0", crew_speed_kmh=30.0)
    with pytest.raises(KeyError, match="does not exist"):
        router.route_to_link("p_missing")
    with pytest.raises(KeyError, match="does not exist"):
        router.route_to_link("p_a", depot_node_id="n_missing")
    with pytest.raises(KeyError, match="does not exist"):
        router.route_to_node("n_missing")


def test_router_rejects_unreachable_link_in_disconnected_graph() -> None:
    """Deliberately disconnect a component and confirm unreachable targets raise ValueError."""
    g = _make_weighted_test_graph()
    g.add_node("iso_a", node_type="junction", x=900.0, y=900.0, elevation_m=0.0)
    g.add_node("iso_b", node_type="junction", x=950.0, y=900.0, elevation_m=0.0)
    g.add_edge("iso_a", "iso_b", link_id="p_iso", link_type="pipe", length_m=50.0)

    router = RepairDispatchRouter(g, default_depot_node_id="n0", crew_speed_kmh=30.0)
    with pytest.raises(ValueError, match="unreachable"):
        router.route_to_link("p_iso")
    with pytest.raises(ValueError, match="unreachable"):
        router.route_to_node("iso_a")


def test_router_rejects_non_positive_edge_weight_and_invalid_speed() -> None:
    """Deliberately pass zero/negative weights and invalid crew speeds and confirm rejection."""
    g = _make_weighted_test_graph()
    with pytest.raises(ValueError, match="crew_speed_kmh"):
        RepairDispatchRouter(g, default_depot_node_id="n0", crew_speed_kmh=0.0)

    router = RepairDispatchRouter(g, default_depot_node_id="n0", crew_speed_kmh=30.0)
    with pytest.raises(ValueError, match="crew_speed_kmh"):
        router.route_to_link("p_a", crew_speed_kmh=-10.0)

    bad_g = _make_weighted_test_graph()
    bad_g["n0"]["n1"]["length_m"] = 0.0
    with pytest.raises(ValueError, match="strictly positive"):
        RepairDispatchRouter(bad_g, default_depot_node_id="n0", crew_speed_kmh=30.0)


def test_real_ltown_dijkstra_routes_all_2019_flagged_events_and_matches_nx_oracle() -> None:
    """Verify real L-Town routes against independent nx.dijkstra_path_length and validate saved JSON."""
    settings = get_settings()
    graph, _ = load_network_graph(settings.epanet_inp_path)
    events_df = pd.read_parquet(settings.adaptive_edge_events_2019_path)

    assert settings.dispatch_routes_2019_path.is_file()
    saved = json.loads(settings.dispatch_routes_2019_path.read_text(encoding="utf-8"))
    assert saved["summary"]["depot_node_id"] == settings.repair_depot_node_id
    assert saved["summary"]["total_events_routed"] == len(events_df)
    assert len(saved["routes"]) == len(events_df)

    # Independently verify path continuity and exact edge-sum optimality on a deterministic sample
    checked_links: set[str] = set()
    for item in saved["routes"]:
        r = item["route"]
        link_id = r["target_link_id"]
        if link_id in checked_links:
            continue
        checked_links.add(link_id)

        node_path = r["node_path"]
        edge_path = r["edge_path"]
        assert node_path[0] == settings.repair_depot_node_id
        assert node_path[-1] == r["arrival_node_id"]
        assert len(edge_path) == len(node_path) - 1
        assert len(r["coordinates"]) == len(node_path)

        path_sum = 0.0
        for idx, (u, v) in enumerate(zip(node_path[:-1], node_path[1:])):
            assert graph.has_edge(u, v)
            assert graph[u][v]["link_id"] == edge_path[idx]
            path_sum += float(graph[u][v]["length_m"])

        oracle_dist = float(
            nx.dijkstra_path_length(
                graph,
                source=settings.repair_depot_node_id,
                target=r["arrival_node_id"],
                weight="length_m",
            )
        )
        assert path_sum == pytest.approx(r["distance_to_endpoint_m"], abs=1e-2)
        assert oracle_dist == pytest.approx(r["distance_to_endpoint_m"], abs=1e-2)
        assert r["total_distance_m"] == pytest.approx(
            r["distance_to_endpoint_m"] + 0.5 * r["pipe_length_m"], abs=1e-2
        )
