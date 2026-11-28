import numpy as np
import pytest

from pandemic_simulation.results import METRICS, EnsembleResult, RunResult, sem


def fake_run(scale, extras=None):
    series = {name: np.arange(4, dtype=float) * scale for name in METRICS}
    series["healthy"] = np.array([100.0, 90, 80, 70])
    for name in ("infected", "hospitalized", "dead", "immune", "isolated"):
        series[name] = np.zeros(4)
    return RunResult(series=series, extras=extras or {})


def test_runs_are_stacked_with_their_extras():
    result = EnsembleResult.from_runs("demo", [fake_run(1, {"x": np.ones(4)}), fake_run(3, {"x": np.zeros(4)})])
    assert (result.n_runs, result.n_days) == (2, 4)
    np.testing.assert_array_equal(result.mean("new_cases"), [0, 2, 4, 6])
    np.testing.assert_array_equal(result["x"], [[1, 1, 1, 1], [0, 0, 0, 0]])
    np.testing.assert_array_equal(result.final("new_cases"), [3, 9])
    assert result.population_size == 100
    assert fake_run(1).n_days == 4


def test_an_ensemble_needs_runs():
    with pytest.raises(ValueError, match="at least one run"):
        EnsembleResult.from_runs("demo", [])


def test_standard_error_is_zero_for_a_single_run():
    np.testing.assert_array_equal(sem(np.ones((1, 5))), np.zeros(5))
    assert sem(np.array([[0.0], [2.0]]))[0] == pytest.approx(1.0)


def test_save_and_load_round_trip(tmp_path):
    original = EnsembleResult.from_runs("demo", [fake_run(1, {"x": np.ones(4)})], {"seed": 3, "params": {"a": 1}})
    path = tmp_path / "nested" / "result.npz"
    original.save(path)
    loaded = EnsembleResult.load(path)
    assert loaded.scenario == "demo"
    assert loaded.metadata == {"seed": 3, "params": {"a": 1}}
    for name in METRICS:
        np.testing.assert_array_equal(loaded[name], original[name])
    np.testing.assert_array_equal(loaded["x"], original["x"])
