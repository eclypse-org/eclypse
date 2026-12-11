from __future__ import annotations

import math
import random

import pytest

from eclypse import policies
from eclypse.policies.distribution.poisson import _sample_poisson
from eclypse.policies.distribution.truncated_normal import _sample_truncated_normal
from tests.unit.policies._helpers import build_graph


def test_uniform_distribution_policy_changes_only_selected_resources():
    graph = build_graph()

    policies.distribution.uniform(
        node_assets="cpu",
        edge_assets="bandwidth",
        node_distribution=(1.5, 1.5),
        edge_distribution=(0.5, 0.5),
    )(graph)

    assert graph.nodes["a"]["cpu"] == 120
    assert graph.nodes["a"]["ram"] == 32
    assert graph.edges["a", "b"]["bandwidth"] == 50
    assert graph.edges["a", "b"]["latency"] == 10


def test_uniform_distribution_validation_and_derived_asset_selection():
    with pytest.raises(ValueError):
        policies.distribution.uniform(node_assets="cpu", node_distribution=(2.0, 1.0))

    with pytest.raises(ValueError):
        policies.distribution.uniform(
            edge_assets="bandwidth", edge_distribution=(2.0, 1.0)
        )

    with pytest.raises(ValueError):
        policies.distribution.uniform()

    graph = build_graph()
    policies.distribution.uniform(
        node_asset_distributions={"cpu": (0.5, 0.5)},
        edge_asset_distributions={"latency": (2.0, 2.0)},
    )(graph)

    assert graph.nodes["a"]["cpu"] == 40
    assert graph.nodes["a"]["ram"] == 32
    assert graph.edges["a", "b"]["latency"] == 20
    assert graph.edges["a", "b"]["bandwidth"] == 100


def test_uniform_distribution_uses_union_of_assets_and_per_asset_overrides():
    graph = build_graph()
    graph.nodes["a"]["storage"] = 40

    policies.distribution.uniform(
        node_assets=["cpu", "ram"],
        node_distribution=(2.0, 2.0),
        node_asset_distributions={"cpu": (0.5, 0.5), "storage": (3.0, 3.0)},
    )(graph)

    assert graph.nodes["a"]["cpu"] == 40
    assert graph.nodes["a"]["ram"] == 64
    assert graph.nodes["a"]["storage"] == 120


def test_uniform_distribution_uses_graph_rng_reproducibly():
    first_graph = build_graph()
    second_graph = build_graph()

    first_policy = policies.distribution.uniform(
        node_assets="cpu",
        edge_assets="latency",
        node_distribution=(0.8, 1.2),
        edge_distribution=(0.8, 1.2),
    )
    second_policy = policies.distribution.uniform(
        node_assets="cpu",
        edge_assets="latency",
        node_distribution=(0.8, 1.2),
        edge_distribution=(0.8, 1.2),
    )

    first_policy(first_graph)
    second_policy(second_graph)

    assert first_graph.nodes["a"]["cpu"] == second_graph.nodes["a"]["cpu"]
    assert (
        first_graph.edges["a", "b"]["latency"]
        == second_graph.edges["a", "b"]["latency"]
    )


def test_normal_distribution_policy_applies_selected_gaussian_multipliers():
    graph = build_graph()

    policies.distribution.normal(
        node_assets="cpu",
        edge_assets="bandwidth",
        node_distribution=(1.5, 0.0),
        edge_distribution=(0.5, 0.0),
    )(graph)

    assert graph.nodes["a"]["cpu"] == 120
    assert graph.nodes["a"]["ram"] == 32
    assert graph.edges["a", "b"]["bandwidth"] == 50
    assert graph.edges["a", "b"]["latency"] == 10


def test_normal_distribution_policy_validates_std_and_supports_per_asset_overrides():
    with pytest.raises(ValueError):
        policies.distribution.normal(node_assets="cpu", node_distribution=(1.0, -0.1))

    graph = build_graph()
    policies.distribution.normal(
        node_asset_distributions={"cpu": (0.5, 0.0)},
        edge_asset_distributions={"latency": (2.0, 0.0)},
    )(graph)

    assert graph.nodes["a"]["cpu"] == 40
    assert graph.nodes["a"]["ram"] == 32
    assert graph.edges["a", "b"]["latency"] == 20
    assert graph.edges["a", "b"]["bandwidth"] == 100


def test_normal_distribution_uses_graph_rng_reproducibly():
    first_graph = build_graph()
    second_graph = build_graph()

    first_policy = policies.distribution.normal(
        node_assets="cpu",
        edge_assets="latency",
        node_distribution=(1.0, 0.1),
        edge_distribution=(1.0, 0.1),
    )
    second_policy = policies.distribution.normal(
        node_assets="cpu",
        edge_assets="latency",
        node_distribution=(1.0, 0.1),
        edge_distribution=(1.0, 0.1),
    )

    first_policy(first_graph)
    second_policy(second_graph)

    assert first_graph.nodes["a"]["cpu"] == second_graph.nodes["a"]["cpu"]
    assert (
        first_graph.edges["a", "b"]["latency"]
        == second_graph.edges["a", "b"]["latency"]
    )


def test_lognormal_distribution_policy_applies_selected_multipliers():
    graph = build_graph()

    policies.distribution.lognormal(
        node_assets="cpu",
        edge_assets="bandwidth",
        node_distribution=(math.log(1.5), 0.0),
        edge_distribution=(math.log(0.5), 0.0),
    )(graph)

    assert graph.nodes["a"]["cpu"] == 120
    assert graph.edges["a", "b"]["bandwidth"] == 50


def test_lognormal_distribution_validates_sigma():
    with pytest.raises(ValueError):
        policies.distribution.lognormal(
            node_assets="cpu", node_distribution=(0.0, -0.1)
        )


def test_beta_distribution_uses_graph_rng_reproducibly(monkeypatch):
    first_graph = build_graph()
    second_graph = build_graph()
    for graph in (first_graph, second_graph):
        policies.distribution.beta(node_assets="cpu", node_distribution=(2.0, 3.0))(
            graph
        )
    assert first_graph.nodes["a"]["cpu"] == second_graph.nodes["a"]["cpu"]
    samples = []

    def sample(*parameters):
        samples.append(parameters)
        return 0.25

    for graph in (first_graph, second_graph):
        graph.nodes["a"]["cpu"] = 80.0
        monkeypatch.setattr(graph.rnd, "betavariate", sample)

    first_policy = policies.distribution.beta(
        node_assets="cpu",
        edge_assets="latency",
        node_distribution=(2.0, 3.0),
        edge_distribution=(2.0, 3.0),
    )
    second_policy = policies.distribution.beta(
        node_assets="cpu",
        edge_assets="latency",
        node_distribution=(2.0, 3.0),
        edge_distribution=(2.0, 3.0),
    )

    first_policy(first_graph)
    second_policy(second_graph)

    assert first_graph.nodes["a"]["cpu"] == 20.0
    assert first_graph.nodes["a"]["cpu"] == second_graph.nodes["a"]["cpu"]
    assert (
        first_graph.edges["a", "b"]["latency"]
        == second_graph.edges["a", "b"]["latency"]
    )

    assert samples == [(2.0, 3.0)] * 6


def test_beta_distribution_validates_parameters():
    with pytest.raises(ValueError):
        policies.distribution.beta(node_assets="cpu", node_distribution=(0.0, 1.0))


def test_gamma_distribution_uses_graph_rng_reproducibly(monkeypatch):
    first_graph = build_graph()
    second_graph = build_graph()
    for graph in (first_graph, second_graph):
        policies.distribution.gamma(node_assets="cpu", node_distribution=(2.0, 0.5))(
            graph
        )
    assert first_graph.nodes["a"]["cpu"] == second_graph.nodes["a"]["cpu"]
    samples = []

    def sample(*parameters):
        samples.append(parameters)
        return 0.25

    for graph in (first_graph, second_graph):
        graph.nodes["a"]["cpu"] = 80.0
        monkeypatch.setattr(graph.rnd, "gammavariate", sample)

    first_policy = policies.distribution.gamma(
        node_assets="cpu",
        edge_assets="latency",
        node_distribution=(2.0, 0.5),
        edge_distribution=(2.0, 0.5),
    )
    second_policy = policies.distribution.gamma(
        node_assets="cpu",
        edge_assets="latency",
        node_distribution=(2.0, 0.5),
        edge_distribution=(2.0, 0.5),
    )

    first_policy(first_graph)
    second_policy(second_graph)

    assert first_graph.nodes["a"]["cpu"] == 20.0
    assert first_graph.nodes["a"]["cpu"] == second_graph.nodes["a"]["cpu"]
    assert (
        first_graph.edges["a", "b"]["latency"]
        == second_graph.edges["a", "b"]["latency"]
    )

    assert samples == [(2.0, 0.5)] * 6


def test_gamma_distribution_validates_parameters():
    with pytest.raises(ValueError):
        policies.distribution.gamma(node_assets="cpu", node_distribution=(-1.0, 1.0))


def test_triangular_distribution_applies_selected_multipliers():
    graph = build_graph()

    policies.distribution.triangular(
        node_assets="cpu",
        edge_assets="bandwidth",
        node_distribution=(1.5, 1.5, 1.5),
        edge_distribution=(0.5, 0.5, 0.5),
    )(graph)

    assert graph.nodes["a"]["cpu"] == 120
    assert graph.edges["a", "b"]["bandwidth"] == 50


def test_triangular_distribution_validates_shape():
    with pytest.raises(ValueError):
        policies.distribution.triangular(
            node_assets="cpu", node_distribution=(2.0, 1.0, 1.5)
        )

    with pytest.raises(ValueError):
        policies.distribution.triangular(
            node_assets="cpu", node_distribution=(1.0, 2.0, 3.0)
        )


def test_truncated_normal_distribution_applies_selected_multipliers():
    graph = build_graph()

    policies.distribution.truncated_normal(
        node_assets="cpu",
        edge_assets="bandwidth",
        node_distribution=(1.5, 0.0),
        edge_distribution=(0.5, 0.0),
        lower=0.0,
        upper=2.0,
    )(graph)

    assert graph.nodes["a"]["cpu"] == 120
    assert graph.edges["a", "b"]["bandwidth"] == 50


def test_truncated_normal_distribution_validates_bounds():
    with pytest.raises(ValueError):
        policies.distribution.truncated_normal(
            node_assets="cpu", node_distribution=(1.0, -0.1)
        )

    with pytest.raises(ValueError):
        policies.distribution.truncated_normal(node_assets="cpu", lower=2.0, upper=1.0)

    with pytest.raises(ValueError):
        policies.distribution.truncated_normal(node_assets="cpu", max_attempts=0)


def test_categorical_distribution_applies_selected_multipliers():
    graph = build_graph()

    policies.distribution.categorical(
        node_assets="cpu",
        edge_assets="bandwidth",
        node_distribution=[1.5],
        edge_distribution=[0.5],
    )(graph)

    assert graph.nodes["a"]["cpu"] == 120
    assert graph.edges["a", "b"]["bandwidth"] == 50


def test_categorical_distribution_supports_weights_and_overrides():
    graph = build_graph()

    policies.distribution.categorical(
        node_asset_distributions={"cpu": [0.5, 1.5]},
        edge_asset_distributions={"latency": [2.0]},
        node_asset_weights={"cpu": [1.0, 0.0]},
        edge_asset_weights={"latency": [1.0]},
    )(graph)

    assert graph.nodes["a"]["cpu"] == 40
    assert graph.nodes["a"]["ram"] == 32
    assert graph.edges["a", "b"]["latency"] == 20


def test_categorical_distribution_validates_inputs():
    with pytest.raises(ValueError):
        policies.distribution.categorical(node_assets="cpu", node_distribution=[])

    with pytest.raises(ValueError):
        policies.distribution.categorical(node_assets="cpu", node_weights=[1.0, 2.0])

    with pytest.raises(ValueError):
        policies.distribution.categorical(
            node_assets="cpu", node_distribution=[1.0], node_weights=[-1.0]
        )

    with pytest.raises(ValueError):
        policies.distribution.categorical(
            node_assets="cpu", node_distribution=[1.0], node_weights=[0.0]
        )

    with pytest.raises(ValueError):
        policies.distribution.categorical(node_asset_weights={"cpu": [1.0]})
    with pytest.raises(ValueError):
        policies.distribution.categorical(
            node_asset_distributions={"ram": [1.0]},
            node_asset_weights={"cpu": [1.0]},
        )


def test_new_distribution_policies_apply_numeric_multipliers():
    graph = build_graph()

    policies.distribution.constant(
        node_assets="cpu",
        edge_assets="bandwidth",
        node_distribution=2.0,
        edge_distribution=0.5,
    )(graph)
    assert graph.nodes["a"]["cpu"] == 160
    assert graph.edges["a", "b"]["bandwidth"] == 50

    policies.distribution.bernoulli(
        node_assets="ram",
        node_distribution=(1.0, 2.0, 0.0),
    )(graph)
    assert graph.nodes["a"]["ram"] == 64

    policies.distribution.empirical(node_assets="cpu", node_distribution=[0.5])(graph)
    assert graph.nodes["a"]["cpu"] == 80

    policies.distribution.discrete(
        edge_assets="latency",
        edge_distribution=[(3.0, 1.0)],
    )(graph)
    assert graph.edges["a", "b"]["latency"] == 30


def test_new_distribution_policies_validate_and_use_seeded_rng(monkeypatch):
    with pytest.raises(ValueError):
        policies.distribution.bernoulli(
            node_assets="cpu", node_distribution=(1.5, 1, 0)
        )
    with pytest.raises(ValueError):
        policies.distribution.exponential(node_assets="cpu", node_distribution=0)
    with pytest.raises(ValueError):
        policies.distribution.poisson(node_assets="cpu", node_distribution=-1)
    with pytest.raises(ValueError):
        policies.distribution.pareto(node_assets="cpu", node_distribution=0)
    with pytest.raises(ValueError):
        policies.distribution.weibull(node_assets="cpu", node_distribution=(0, 1))
    with pytest.raises(ValueError):
        policies.distribution.empirical(node_assets="cpu", node_distribution=[])
    with pytest.raises(ValueError):
        policies.distribution.discrete(node_assets="cpu", node_distribution=[(1, 0)])

    for builder, distribution, method, parameters in [
        (policies.distribution.exponential, 1.0, "expovariate", (1.0,)),
        (policies.distribution.pareto, 2.0, "paretovariate", (2.0,)),
        (policies.distribution.weibull, (1.0, 2.0), "weibullvariate", (1.0, 2.0)),
    ]:
        samples = []

        def sample(*args, samples=samples):
            samples.append(args)
            return 1.5

        graph = build_graph()
        monkeypatch.setattr(graph.rnd, method, sample)
        policy = builder(node_assets="cpu", node_distribution=distribution)
        policy(graph)
        assert graph.nodes["a"]["cpu"] == 120
        assert graph.nodes["b"]["cpu"] == 75
        assert graph.nodes["a"]["ram"] == 32
        assert samples == [parameters] * 2

    graph = build_graph()
    policies.distribution.poisson(node_assets="cpu", node_distribution=0)(graph)
    assert graph.nodes["a"]["cpu"] == graph.nodes["b"]["cpu"] == 0
    assert _sample_poisson(random.Random(1), 0) == 0
    rng = random.Random(7)
    counts = [_sample_poisson(rng, 31) for _ in range(200)]
    assert all(value >= 0 and value == int(value) for value in counts)
    assert len(set(counts)) > 1
    assert sum(counts) / len(counts) == pytest.approx(31, rel=0.15)

    class AlwaysOutOfBoundsRandom:
        def gauss(self, *_args):
            return 10.0

    assert (
        _sample_truncated_normal(
            AlwaysOutOfBoundsRandom(),
            (10.0, 0.0),
            lower=0.0,
            upper=1.0,
            max_attempts=1,
        )
        == 1.0
    )


def test_distribution_basis_initial_uses_first_seen_value():
    graph = build_graph()

    policy = policies.distribution.constant(
        node_assets="cpu",
        node_distribution=0.5,
        basis="initial",
    )
    policy(graph)
    assert graph.nodes["a"]["cpu"] == 40

    graph.nodes["a"]["cpu"] = 200
    policy(graph)
    assert graph.nodes["a"]["cpu"] == 40
