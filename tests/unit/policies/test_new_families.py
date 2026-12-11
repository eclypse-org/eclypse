from __future__ import annotations

import pytest

from eclypse import policies
from tests.unit.policies._helpers import build_graph


def test_compose_family_combines_policies():
    graph = build_graph()

    def add_cpu(target_graph):
        target_graph.nodes["a"].update(cpu=81)

    def add_ram(target_graph):
        target_graph.nodes["a"].update(ram=33)

    policies.compose.chain(add_cpu, add_ram)(graph)
    assert graph.nodes["a"]["cpu"] == 81
    assert graph.nodes["a"]["ram"] == 33

    graph.nodes["a"]["cpu"] = 0
    policies.compose.conditional(lambda _: True, add_cpu)(graph)
    assert graph.nodes["a"]["cpu"] == 81
    graph.nodes["a"]["ram"] = 0
    policies.compose.conditional(lambda _: False, add_ram)(graph)
    assert graph.nodes["a"]["ram"] == 0

    graph.nodes["a"]["cpu"] = 0
    policies.compose.one_of(add_cpu)(graph)
    assert graph.nodes["a"]["cpu"] == 81
    policies.compose.weighted_choice([add_ram], [1.0])(graph)
    assert graph.nodes["a"]["ram"] == 33

    with pytest.raises(ValueError):
        policies.compose.one_of()
    with pytest.raises(ValueError):
        policies.compose.weighted_choice([add_cpu], [1.0, 2.0])
    with pytest.raises(ValueError):
        policies.compose.weighted_choice([add_cpu], [-1.0])
    with pytest.raises(ValueError):
        policies.compose.weighted_choice([add_cpu], [0.0])


def test_workload_family_updates_load_values():
    graph = build_graph()
    graph.nodes["a"]["users"] = 0
    graph.edges["a", "b"]["traffic"] = 0

    arrivals = policies.workload.arrival_process(2, node_assets="users")
    for _ in range(20):
        before = graph.nodes["a"]["users"]
        arrivals(graph)
        assert graph.nodes["a"]["users"] >= before
    assert graph.nodes["a"]["users"] > 0
    assert graph.nodes["b"].get("users") is None

    policies.workload.traffic_matrix({("a", "b"): 12})(graph)
    assert graph.edges["a", "b"]["traffic"] == 12
    policies.workload.traffic_matrix({("a", "b"): 3}, additive=True)(graph)
    assert graph.edges["a", "b"]["traffic"] == 15
    policies.workload.traffic_matrix({("missing", "edge"): 99})(graph)
    assert graph.edges["a", "b"]["traffic"] == 15

    policy = policies.workload.diurnal_load(
        amplitude=1,
        period=4,
        node_assets="cpu",
    )
    policy(graph)
    policy(graph)
    assert graph.nodes["a"]["cpu"] == 160

    with pytest.raises(ValueError):
        policies.workload.arrival_process(-1, node_assets="users")
    with pytest.raises(ValueError):
        policies.workload.arrival_process(1)
    with pytest.raises(ValueError):
        policies.workload.diurnal_load(amplitude=1, period=0, node_assets="cpu")
    with pytest.raises(ValueError):
        policies.workload.diurnal_load(amplitude=1, period=1)


def test_diurnal_load_basis_initial_uses_first_seen_value():
    graph = build_graph()

    policy = policies.workload.diurnal_load(
        amplitude=1,
        period=4,
        node_assets="cpu",
        basis="initial",
    )
    policy(graph)
    assert graph.nodes["a"]["cpu"] == 80

    graph.nodes["a"]["cpu"] = 200
    policy(graph)
    assert graph.nodes["a"]["cpu"] == 160


def test_topology_family_mutates_graph_structure():
    graph = build_graph()

    policies.topology.add_node("c", cpu=1, ram=1, availability=1.0)(graph)
    assert graph.has_node("c")

    policies.topology.add_edge("b", "c", latency=1, bandwidth=1)(graph)
    assert graph.has_edge("b", "c")

    before_edges = set(graph.edges)
    policies.topology.rewire([("a", "b")], probability=1.0)(graph)
    assert not graph.has_edge("a", "b")
    assert graph.number_of_edges() == len(before_edges)
    assert len(set(graph.edges) - before_edges) == 1
    assert all(source != target for source, target in graph.edges)

    policies.topology.churn(
        add_probability=1.0,
        candidate_nodes={"d": {"cpu": 1, "ram": 1, "availability": 1.0}},
    )(graph)
    assert graph.has_node("d")
    policies.topology.churn(remove_probability=1.0)(graph)
    assert list(graph.nodes) == []

    policies.topology.remove_node("d")(graph)
    assert not graph.has_node("d")
    with pytest.raises(KeyError):
        policies.topology.remove_node("d", missing="error")(graph)

    tiny_graph = build_graph()
    tiny_graph.remove_node("b")
    policies.topology.rewire([("a", "b")])(tiny_graph)
    assert list(tiny_graph.nodes) == ["a"]


def test_constraints_family_enforces_numeric_invariants():
    graph = build_graph()

    policies.constraints.clamp_values(upper=60, node_assets="cpu")(graph)
    assert graph.nodes["a"]["cpu"] == 60

    policies.constraints.round_int(node_assets="availability")(graph)
    assert graph.nodes["a"]["availability"] == 1

    policies.constraints.clamp_values(lower=70, edge_assets="bandwidth")(graph)
    assert graph.edges["a", "b"]["bandwidth"] == 100

    policies.constraints.normalise(100, node_assets="cpu")(graph)
    assert graph.nodes["a"]["cpu"] + graph.nodes["b"]["cpu"] == 100


def test_topology_skips_missing_existing_and_unrewirable_edges():
    graph = build_graph()
    original_nodes = {node: dict(data) for node, data in graph.nodes.data()}
    original_edges = list(graph.edges.data())
    policies.topology.add_node("a", cpu=1)(graph)
    policies.topology.add_edge("a", "b", latency=1)(graph)
    policies.topology.add_edge("missing", "b", latency=1)(graph)
    policies.topology.churn(add_probability=1, candidate_nodes={"a": {"cpu": 1}})(graph)
    policies.topology.rewire([("missing", "edge"), ("a", "b")])(graph)
    policies.topology.rewire([("a", "b")], probability=0)(graph)
    assert list(graph.edges.data()) == original_edges
    assert {node: dict(data) for node, data in graph.nodes.data()} == original_nodes
    policies.topology.remove_node("a")(graph)
    assert list(graph.nodes) == ["b"]
