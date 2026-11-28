import numpy as np
import pytest

from pandemic_simulation import SimulationConfig, simulate, with_overrides
from pandemic_simulation.engine import DayContext, Policy
from pandemic_simulation.results import METRICS
from pandemic_simulation.state import Status


@pytest.fixture
def config(town):
    return SimulationConfig(population=town.config, n_days=40, initial_infections=20)


class Spy(Policy):
    def __init__(self):
        self.calls = []

    def before_day(self, ctx: DayContext) -> None:
        self.calls.append(("before", ctx.day))

    def after_day(self, ctx: DayContext) -> None:
        self.calls.append(("after", ctx.day))
        ctx.record("weekend", float(ctx.is_weekend))


def test_series_cover_every_metric_for_every_day(town, config, rng):
    result = simulate(town, config, Policy(), rng)
    assert set(result.series) == set(METRICS)
    assert all(series.shape == (40,) for series in result.series.values())
    assert result.history is None
    assert result.timings == {}


def test_the_census_always_adds_up_to_the_population(town, config, rng):
    result = simulate(town, config, Policy(), rng)
    census = sum(result.series[s] for s in ("healthy", "infected", "hospitalized", "dead", "immune", "isolated"))
    np.testing.assert_array_equal(census, town.n_individuals)
    assert (np.diff(result.series["dead"]) >= 0).all()


def test_policy_hooks_wrap_every_day_in_order(town, config, rng):
    spy = Spy()
    result = simulate(town, with_overrides(config, {"n_days": 3}), spy, rng)
    assert spy.calls == [("before", 0), ("after", 0), ("before", 1), ("after", 1), ("before", 2), ("after", 2)]
    assert result.extras["weekend"].tolist() == [0.0, 0.0, 0.0]


def test_days_five_and_six_of_each_week_are_the_weekend(town, config, rng):
    result = simulate(town, with_overrides(config, {"n_days": 14}), Spy(), rng)
    assert np.flatnonzero(result.extras["weekend"]).tolist() == [5, 6, 12, 13]


def test_recording_a_builtin_metric_is_refused(town, config, rng):
    class Bad(Policy):
        def after_day(self, ctx):
            ctx.record("dead", 1.0)

    with pytest.raises(ValueError, match="built-in"):
        simulate(town, config, Bad(), rng)


def test_history_records_the_status_of_everyone_each_day(town, config, rng):
    result = simulate(town, config, Policy(), rng, record_history=True)
    assert result.history.shape == (40, town.n_individuals)
    np.testing.assert_array_equal((result.history == Status.DEAD).sum(axis=1), result.series["dead"])


def test_profiling_times_each_step(town, config, rng):
    result = simulate(town, config, Policy(), rng, profile=True)
    assert {"houses", "transport", "workplaces", "stores", "disease", "policy"} <= set(result.timings)


def test_daily_callback(town, config, rng):
    days = []
    simulate(town, with_overrides(config, {"n_days": 4}), Policy(), rng, on_day=days.append)
    assert days == [0, 1, 2, 3]


def test_population_must_match_the_configuration(town, rng):
    with pytest.raises(ValueError, match="population"):
        simulate(town, SimulationConfig(), Policy(), rng)


def test_same_seed_same_run(town, config):
    a = simulate(town, config, Policy(), np.random.default_rng(5))
    b = simulate(town, config, Policy(), np.random.default_rng(5))
    for name in METRICS:
        np.testing.assert_array_equal(a.series[name], b.series[name])


def test_runs_do_not_alter_the_shared_population(town, config, rng):
    behavior = town.behavior.copy()

    class Rogue(Policy):
        def before_day(self, ctx):
            ctx.state.behavior *= 2

    simulate(town, config, Rogue(), rng)
    np.testing.assert_array_equal(town.behavior, behavior)
