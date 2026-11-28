"""Statistical checks of the model against analytic expectations.

Unit tests prove each rule does what the code says; these prove the code
says what the model means. Tolerances are about four standard errors, and
every test uses a fixed seed, so they are deterministic.
"""

import dataclasses

import numpy as np
import pytest

from pandemic_simulation import (
    PopulationConfig,
    SimulationConfig,
    build_population,
    dynamics,
    get_scenario,
    run_scenario,
    simulate,
)
from pandemic_simulation import demographics as demo
from pandemic_simulation.config import ContactRates
from pandemic_simulation.engine import Policy
from pandemic_simulation.policies import ImportedCases

from helpers import NO_CONTACT, H, I, make_population, make_state

pytestmark = pytest.mark.validation


def binomial_tolerance(p, n, sigmas=4.5):
    return sigmas * np.sqrt(p * (1 - p) / n)


def mean_final(result, *statuses):
    return float(sum(result.final(s) for s in statuses).mean())


def test_independent_infectors_combine_their_risk():
    """Two contagious housemates with behaviours 0.8 and 1.2 infect with 1 - (1 - 0.4)(1 - 0.6).

    Regression: behaviours used to be multiplied, so this was 0.5 * 0.8 * 1.2 = 0.48,
    and a household got *safer* as more of its members fell ill.
    """
    n_houses = 6000
    pop = make_population([3] * n_houses, behavior=np.tile([0.8, 1.2, 1.0], n_houses))
    state = make_state(pop, [I, I, H] * n_houses)
    infected = dynamics.propagate_in_houses(
        pop, state, dataclasses.replace(NO_CONTACT, house=0.5), np.random.default_rng(1)
    )
    expected = 1 - (1 - 0.4) * (1 - 0.6)
    assert infected / n_houses == pytest.approx(expected, abs=binomial_tolerance(expected, n_houses))


def test_infection_fatality_rate_matches_the_age_table():
    """Infect everyone with ample ICU capacity: deaths per decade of age must match the input table."""
    config = SimulationConfig(
        population=PopulationConfig(n_individuals=60_000),
        rates=ContactRates(remote_work=1.0, house=0.0, work=0.0, store=0.0, transport=0.0),
        n_days=40,  # outcomes are decided by day 31
        initial_infections=60_000,
        icu_beds_per_1k=1e6,
    )
    pop = build_population(config.population, np.random.default_rng(0))
    run = simulate(pop, config, Policy(), np.random.default_rng(1), record_history=True)
    dead = run.history[-1] == 3
    decade = np.minimum(pop.age // 10, 8)
    for d in range(9):
        members = decade == d
        n = int(members.sum())
        if n < 300:
            continue
        expected = demo.MORTALITY_BY_DECADE[d]
        assert dead[members].mean() == pytest.approx(expected, abs=binomial_tolerance(expected, n) + 1e-9), d


def test_no_transmission_means_no_new_cases(town):
    config = SimulationConfig(
        population=town.config,
        rates=ContactRates(house=0.0, work=0.0, store=0.0, transport=0.0),
        initial_infections=50,
        n_days=60,
    )
    run = simulate(town, config, Policy(), np.random.default_rng(3))
    assert run.series["new_cases"].sum() == 0
    assert (run.series["healthy"] == run.series["healthy"][0]).all()


def test_every_infection_is_accounted_for(town):
    """With no initial cases and lasting immunity, everyone ever infected came through new_cases."""
    config = SimulationConfig(population=town.config, initial_infections=0, n_days=90)
    run = simulate(town, config, ImportedCases(per_day=2), np.random.default_rng(4))
    assert town.n_individuals - run.series["healthy"][-1] == run.series["new_cases"].sum()


def test_daily_reproduction_proxy_is_new_cases_per_contagious_individual(town):
    config = SimulationConfig(population=town.config, initial_infections=30, n_days=60)
    run = simulate(town, config, Policy(), np.random.default_rng(5))
    np.testing.assert_allclose(run.series["r_daily"], run.series["new_cases"] / (1 + run.series["contagious"]))


def test_full_lockdown_still_lets_the_virus_spread_at_home():
    """Regression: the lockdown interpolation used to zero every probability at full lockdown."""
    scenario = get_scenario(7)
    config = scenario.configure({"population.n_individuals": 2000, "n_days": 13, "initial_infections": 30})
    result = run_scenario(scenario, config, {"relock": False}, n_runs=4, seed=6)
    np.testing.assert_array_equal(result["lockdown"], 1.0)  # never unlocked within 13 days
    assert result["new_cases"].sum() > 0


def ensemble(overrides, n_runs=6, seed=7, scenario_id=0):
    scenario = get_scenario(scenario_id)
    base = {"population.n_individuals": 2000, "n_days": 120, "initial_infections": 20}
    return run_scenario(scenario, scenario.configure({**base, **overrides}), {}, n_runs=n_runs, seed=seed)


@pytest.mark.parametrize(
    ("safer", "riskier"),
    [
        # The house rate is per contagious day, so household spread saturates quickly above ~0.1.
        ({"rates.house": 0.01}, {"rates.house": 0.6}),
        ({"rates.remote_work": 0.98}, {"rates.remote_work": 0.3, "rates.work": 0.05}),
        ({"rates.store": 0.0}, {"rates.store": 0.3, "rates.store_preference": 0.3}),
    ],
)
def test_more_contact_means_a_larger_epidemic(safer, riskier):
    attack = [
        mean_final(ensemble(o), "immune", "dead", "infected", "hospitalized", "isolated") for o in (safer, riskier)
    ]
    assert attack[1] > 1.3 * attack[0]


def test_saturated_intensive_care_costs_lives():
    plenty, scarce = (ensemble({"icu_beds_per_1k": b}, scenario_id=-1) for b in (1000.0, 0.01))
    assert mean_final(scarce, "dead") > 1.2 * mean_final(plenty, "dead")


def test_more_contagious_variants_kill_more():
    scenario = get_scenario(10)
    config = scenario.configure({"population.n_individuals": 2000, "n_days": 120})
    result = run_scenario(
        scenario, config, scenario.parse_parameters(["0", "C", "false"]), n_runs=4, seed=8, n_variants=3
    )
    deaths = result.deaths.mean(axis=0)
    assert deaths[0] < deaths[1] < deaths[2]


def test_vaccinating_the_elderly_saves_lives():
    scenario = get_scenario(9)
    config = scenario.configure({"population.n_individuals": 3000, "n_days": 150})
    deaths = [
        mean_final(run_scenario(scenario, config, {"daily_vaccination_rate": rate}, n_runs=6, seed=9), "dead")
        for rate in (0.0, 0.02)
    ]
    assert deaths[1] < 0.8 * deaths[0]


def test_households_reproduce_the_moroccan_size_distribution():
    pop = build_population(PopulationConfig(n_individuals=30_000), np.random.default_rng(10))
    sizes = np.diff(pop.house_indptr)[:-1]
    # floor() of a normal(4.52, 4.71) clipped to [1, 10]
    assert sizes.mean() == pytest.approx(4.1, abs=0.1)
    assert pop.is_adult.sum() == np.minimum(np.diff(pop.house_indptr), 2).sum()
