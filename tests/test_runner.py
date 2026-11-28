import numpy as np
import pytest

from pandemic_simulation import EnsembleResult, SweepResult, get_scenario, run_scenario
from pandemic_simulation.results import METRICS
from pandemic_simulation.runner import population_for, resolve_workers

SMALL = {"population.n_individuals": 600, "n_days": 30}


@pytest.fixture
def four_cpus(monkeypatch):
    """Make sure parallel tests really use a process pool, even on a single-CPU machine."""
    monkeypatch.setattr("os.cpu_count", lambda: 4)


def run(scenario_id, params=(), **kwargs):
    scenario = get_scenario(scenario_id)
    return run_scenario(scenario, scenario.configure(SMALL), scenario.parse_parameters(list(params)), **kwargs)


def test_ensemble_stacks_runs(rng):
    result = run(0, n_runs=3, seed=1)
    assert isinstance(result, EnsembleResult)
    assert result.n_runs == 3
    assert result.n_days == 30
    assert result.metadata["icu_beds"] == pytest.approx(0.085 * 0.6)
    assert result.metadata["config"]["population"]["n_individuals"] == 600
    assert result.metadata["version"]
    assert set(result.outcomes) >= {"deaths", "attack_rate", "r_initial", "generation_interval"}
    assert result.outcomes["deaths"].shape == (3,)


def test_seed_determines_everything():
    a, b = run(-1, n_runs=2, seed=9), run(-1, n_runs=2, seed=9)
    for name in METRICS:
        np.testing.assert_array_equal(a[name], b[name])
    assert not np.array_equal(a["new_cases"], run(-1, n_runs=2, seed=10)["new_cases"])


def test_runs_are_independent_of_each_other():
    two = run(-1, n_runs=2, seed=3)
    three = run(-1, n_runs=3, seed=3)
    np.testing.assert_array_equal(two["dead"], three["dead"][:2])


@pytest.mark.usefixtures("four_cpus")
def test_parallel_runs_reproduce_serial_runs():
    serial = run(-1, n_runs=4, seed=5, workers=1)
    parallel = run(-1, n_runs=4, seed=5, workers=2)
    for name in METRICS:
        np.testing.assert_array_equal(serial[name], parallel[name])


def test_sweeps_report_deaths_per_run_and_variant():
    result = run(10, ["-1", "C", "false"], n_runs=2, seed=1, n_variants=3)
    assert isinstance(result, SweepResult)
    assert result.deaths.shape == (2, 3)
    assert result.n_runs == 2
    np.testing.assert_allclose(result.values, [0.25, 0.75, 1.25])


@pytest.mark.usefixtures("four_cpus")
def test_parallel_sweep_matches_serial_sweep():
    serial = run(10, ["-1", "I", "true"], n_runs=2, seed=2, n_variants=2)
    parallel = run(10, ["-1", "I", "true"], n_runs=2, seed=2, n_variants=2, workers=2)
    np.testing.assert_array_equal(serial.deaths, parallel.deaths)


def test_progress_is_reported_for_every_run():
    calls = []
    run(0, n_runs=3, progress=lambda done, total: calls.append((done, total)))
    assert calls == [(1, 3), (2, 3), (3, 3)]


def test_a_prebuilt_population_can_be_reused():
    scenario = get_scenario(0)
    config = scenario.configure(SMALL)
    population = population_for(config, 4)
    a = run_scenario(scenario, config, {}, seed=4, population=population)
    b = run_scenario(scenario, config, {}, seed=4)
    np.testing.assert_array_equal(a["dead"], b["dead"])


def test_at_least_one_run_is_required():
    with pytest.raises(ValueError, match="n_runs"):
        run(0, n_runs=0)


def test_a_sweep_needs_at_least_one_variant():
    with pytest.raises(ValueError, match="n_variants"):
        run(10, ["-1", "C", "false"], n_variants=0)


@pytest.mark.parametrize(
    ("requested", "cpus", "expected"), [(1, 8, 1), (4, 8, 4), (64, 8, 8), (0, 8, 1), (-2, 8, 6), (-9, 8, 1)]
)
def test_worker_count_resolution(monkeypatch, requested, cpus, expected):
    monkeypatch.setattr("os.cpu_count", lambda: cpus)
    assert resolve_workers(requested) == expected


def test_sweeps_over_structure_rebuild_the_town_and_keep_ints():
    from pandemic_simulation.runner import run_sweep, sweep_values

    scenario = get_scenario(0)
    variants = sweep_values(scenario.configure(SMALL), "population.n_individuals", [300, 600])
    assert [c.population.n_individuals for _, c in variants] == [300, 600]
    assert isinstance(variants[0][1].population.n_individuals, int)
    result = run_sweep(scenario, variants, {}, "population.n_individuals", n_runs=2, seed=1)
    assert result.outcomes["attack_rate"].shape == (2, 2)
    with pytest.raises(ValueError, match="at least one value"):
        run_sweep(scenario, [], {}, "x")


def test_sweep_uses_common_random_numbers():
    from pandemic_simulation.runner import run_sweep, sweep_values

    scenario = get_scenario(-1)
    variants = sweep_values(scenario.configure(SMALL), "rates.house", [0.5, 0.5])
    result = run_sweep(scenario, variants, {}, "rates.house", n_runs=3, seed=2)
    np.testing.assert_array_equal(result.outcomes["deaths"][:, 0], result.outcomes["deaths"][:, 1])
