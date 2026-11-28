"""Estimators computed on hand-written transmission logs."""

import numpy as np
import pytest

from pandemic_simulation import analysis


def test_offspring_counts_secondary_infections_per_episode():
    np.testing.assert_array_equal(analysis.offspring_counts(np.array([-1, 0, 0, 1, -1])), [2, 1, 0, 0, 0])


def test_cohort_reproduction_is_censored_at_the_end_and_nan_without_infections():
    day = np.array([0, 0, 1, 3])
    offspring = np.array([2, 0, 1, 5])
    r = analysis.cohort_reproduction(day, offspring, n_days=5, censor=2)
    np.testing.assert_allclose(r, [1.0, 1.0, np.nan, np.nan, np.nan])


def test_initial_reproduction_needs_the_whole_initial_phase_observed():
    # 100 people: the initial phase is the first 5 episodes.
    day = np.array([0, 0, 2, 4, 6, 9])
    offspring = np.array([3, 1, 2, 0, 1, 7])
    assert analysis.initial_reproduction(day, offspring, 100, n_days=30, censor=10) == pytest.approx(7 / 5)
    # Regression: a short run used to keep only the early, seed-dominated episodes.
    assert np.isnan(analysis.initial_reproduction(day, offspring, 100, n_days=15, censor=10))
    assert np.isnan(analysis.initial_reproduction(day[:0], offspring[:0], 100, n_days=30, censor=10))


def test_initial_reproduction_of_a_small_outbreak_uses_all_its_episodes():
    day, offspring = np.array([0, 3]), np.array([1, 0])
    assert analysis.initial_reproduction(day, offspring, 1000, n_days=30, censor=10) == 0.5


def test_generation_interval_only_counts_fully_observed_infectors():
    day = np.array([0, 4, 6, 20, 25])
    source = np.array([-1, 0, 0, 1, 3])
    # Episode 3 (day 20) is past n_days - censor = 15: its offspring do not count.
    assert analysis.generation_interval(day, source, n_days=25, censor=10) == pytest.approx((4 + 6 + 16) / 3)
    assert np.isnan(analysis.generation_interval(day[:1], source[:1], n_days=25, censor=10))


def test_estimates_ignore_nan_runs():
    e = analysis.estimate(np.array([1.0, np.nan, 3.0]))
    assert (e.mean, e.n) == (2.0, 2)
    assert np.isnan(analysis.estimate(np.array([np.nan])).mean)
    np.testing.assert_allclose(analysis.nanmean(np.array([[1.0, np.nan], [3.0, np.nan]])), [2.0, np.nan])
