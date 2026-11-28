import numpy as np
import pytest

from pandemic_simulation import demographics as demo


def test_truncated_normal_stays_in_bounds(rng):
    values = demo.truncated_normal(rng, 10_000, mean=0, std=3, low=-1, high=2)
    assert values.size == 10_000
    assert values.min() >= -1
    assert values.max() <= 2


@pytest.mark.parametrize("n", [2, 3, 17, 1000, 35_000])
def test_household_sizes_add_up_to_the_population(rng, n):
    sizes = demo.household_sizes(rng, n)
    assert sizes.sum() == n
    assert sizes.min() >= 1
    assert sizes.max() <= 10


def test_household_sizes_have_the_moroccan_mean(rng):
    sizes = demo.household_sizes(rng, 200_000)[:-1]  # the last household is truncated
    # floor() of a clipped normal: the mean drops by about half a person.
    assert 3.8 < sizes.mean() < 4.6


@pytest.mark.parametrize("n", [1, 2, 49, 5000])
def test_company_sizes_employ_every_worker(rng, n):
    sizes = demo.company_sizes(rng, n)
    assert sizes.sum() == n
    assert sizes.min() >= 1
    assert sizes.max() < 50


@pytest.mark.parametrize("adult", [True, False])
def test_ages_follow_the_pyramid(rng, adult):
    bands = demo.AGE_PYRAMID[demo.ADULT_AGE_BANDS if adult else demo.CHILD_AGE_BANDS]
    ages = demo.sample_ages(rng, 200_000, adult=adult)
    observed = np.array([((ages >= lo) & (ages <= hi)).mean() for lo, hi, _ in bands])
    expected = bands[:, 2] / bands[:, 2].sum()
    np.testing.assert_allclose(observed, expected, atol=0.004)


def test_every_age_in_a_band_is_reachable(rng):
    # Regression: ages used to be drawn in [low, high), so 24, 29, ... never occurred.
    ages = demo.sample_ages(rng, 100_000, adult=True)
    assert {24, 29, 34}.issubset(set(ages.tolist()))


def test_rates_are_looked_up_by_decade_and_capped():
    ages = np.array([0, 9, 10, 55, 79, 80, 104])
    rates = demo.rate_by_age(demo.INFECTION_FATALITY_BY_DECADE, ages)
    expected = demo.INFECTION_FATALITY_BY_DECADE[[0, 0, 1, 5, 7, 8, 8]]
    np.testing.assert_array_equal(rates, expected)


def test_behaviour_is_centered_on_one(rng):
    values = demo.behaviors(rng, 50_000)
    assert values.min() >= 0.5
    assert values.max() <= 1.5
    assert values.mean() == pytest.approx(1.0, abs=0.01)


def test_workplaces_cluster_downtown(rng):
    values = demo.center_weighted_uniform(rng, (50_000,))
    assert values.min() >= 0
    assert values.max() <= 1
    assert np.mean(np.abs(values - 0.5) < 0.1) > 0.5


def test_clinical_ratios_are_consistent():
    # Every hospitalised case is symptomatic, and deaths do not exceed hospitalisations
    # (except for the 0-9 band, where the published IFR is negligible and not modelled).
    assert (demo.HOSPITALIZATION_BY_DECADE <= demo.SYMPTOMATIC_BY_DECADE).all()
    assert (demo.INFECTION_FATALITY_BY_DECADE[1:] <= demo.HOSPITALIZATION_BY_DECADE[1:]).all()
    assert (np.diff(demo.INFECTION_FATALITY_BY_DECADE) > 0).all()  # fatality grows with age
