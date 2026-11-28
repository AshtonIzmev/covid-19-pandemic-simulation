"""Epidemiological quantities derived from a run's transmission tree, and outcome summaries.

Reproduction numbers
--------------------
``r_effective[t]`` is the *case* (cohort) reproduction number: the mean number
of people infected by those who were themselves infected on day ``t``. It is
exact for the simulated epidemic, unlike estimates from case counts, but it is
only known once the cohort has stopped transmitting: days closer to the end of
the run than the longest possible infection are reported as NaN (censored).

``r_initial`` is the mean number of secondary infections of the episodes that
started before 5% of the population had been infected, the simulation's
analogue of R0 for the scenario's initial conditions.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

import numpy as np

from pandemic_simulation._arrays import FloatArray, IntArray

#: Share of the population infected before which episodes count towards ``r_initial``.
INITIAL_PHASE = 0.05


def offspring_counts(source_episode: IntArray) -> IntArray:
    """Number of secondary infections caused by each episode of the log."""
    sources = source_episode[source_episode >= 0]
    return np.bincount(sources, minlength=source_episode.size).astype(np.int64)


def cohort_reproduction(day: IntArray, offspring: IntArray, n_days: int, censor: int) -> FloatArray:
    """Mean offspring of the episodes started on each day; NaN when censored or empty."""
    counts = np.bincount(day, minlength=n_days)[:n_days]
    totals = np.bincount(day, weights=offspring, minlength=n_days)[:n_days]
    result = np.full(n_days, np.nan)
    observable = (counts > 0) & (np.arange(n_days) < n_days - censor)
    result[observable] = totals[observable] / counts[observable]
    return result


def initial_reproduction(day: IntArray, offspring: IntArray, n_individuals: int, n_days: int, censor: int) -> float:
    """Mean offspring of the episodes of the initial phase of the epidemic.

    NaN when the phase is not fully observed: if the run ends before the
    episodes of the initial phase have stopped transmitting, keeping only the
    early ones would bias the estimate towards the seeds' larger offspring.
    """
    size = max(1, int(INITIAL_PHASE * n_individuals))
    phase = day[:size]
    if phase.size == 0 or phase[-1] >= n_days - censor:
        return float("nan")
    return float(offspring[:size].mean())


def generation_interval(day: IntArray, source_episode: IntArray, n_days: int, censor: int) -> float:
    """Mean number of days between an infector's infection and the infections they cause.

    Only infectors whose transmission is fully observed (infected before
    ``n_days - censor``) count, so that short runs are not biased towards
    short intervals.
    """
    linked = source_episode >= 0
    linked[linked] = day[source_episode[linked]] < n_days - censor
    if not linked.any():
        return float("nan")
    return float((day[linked] - day[source_episode[linked]]).mean())


def nanmean(values: FloatArray, axis: int = 0) -> FloatArray:
    """Mean ignoring NaN, NaN where every value is NaN (without numpy's warning)."""
    valid = ~np.isnan(values)
    count = valid.sum(axis=axis)
    total = np.where(valid, values, 0.0).sum(axis=axis)
    with np.errstate(invalid="ignore", divide="ignore"):
        result: FloatArray = np.where(count > 0, total / np.maximum(count, 1), np.nan)
    return result


@dataclass(frozen=True)
class Estimate:
    """Mean of an outcome over runs, with the 2.5% and 97.5% percentiles across runs."""

    mean: float
    low: float
    high: float
    n: int

    def as_dict(self) -> dict[str, float | int]:
        return {"mean": self.mean, "low": self.low, "high": self.high, "n": self.n}


def estimate(values: FloatArray) -> Estimate:
    finite = values[np.isfinite(values)]
    if finite.size == 0:
        return Estimate(float("nan"), float("nan"), float("nan"), 0)
    low, high = np.percentile(finite, [2.5, 97.5])
    return Estimate(float(finite.mean()), float(low), float(high), int(finite.size))


def run_outcomes(
    series: Mapping[str, FloatArray],
    scalars: Mapping[str, float],
    n_individuals: int,
    icu_beds: float,
    icu_fraction: float,
) -> dict[str, float]:
    """Headline outcomes of one run."""
    hospitalized = series["hospitalized"]
    infections = scalars["infections_total"]
    return {
        "attack_rate": infections / n_individuals,
        "deaths": float(series["dead"][-1]),
        "death_rate": float(series["dead"][-1]) / n_individuals,
        "peak_hospitalized": float(np.max(hospitalized)),
        "peak_day": float(np.argmax(series["infected"] + series["isolated"] + hospitalized)),
        "icu_saturated_days": float(np.count_nonzero(hospitalized * icu_fraction > icu_beds)),
        "r_initial": scalars["r_initial"],
        "generation_interval": scalars["generation_interval"],
    }


#: Human-readable labels of the outcomes, in display order.
OUTCOME_LABELS = {
    "attack_rate": "Infections per inhabitant",
    "deaths": "Deaths",
    "death_rate": "Deaths per inhabitant",
    "peak_hospitalized": "Peak hospitalised",
    "peak_day": "Day of the epidemic peak",
    "icu_saturated_days": "Days with ICU saturated",
    "r_initial": "Initial reproduction number",
    "generation_interval": "Generation interval (days)",
}
