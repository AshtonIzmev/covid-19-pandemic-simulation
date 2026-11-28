"""Calibrate transmissibility against a target reproduction number.

Contact probabilities are not directly observable, while the basic
reproduction number of an epidemic is (for SARS-CoV-2's ancestral strain,
estimates mostly fall between 2 and 4). :func:`calibrate_transmission` finds
the factor that, applied to every per-contact probability, makes the
simulated initial reproduction number (see :mod:`pandemic_simulation.analysis`)
match a target.

Every evaluation reuses the same population and run seeds (common random
numbers), which makes the simulated reproduction number a nearly monotone
function of the factor and lets a bisection converge quickly.
"""

from __future__ import annotations

import dataclasses
import math
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

from pandemic_simulation.analysis import INITIAL_PHASE, Estimate, estimate
from pandemic_simulation.config import ConfigError, ContactRates, SimulationConfig
from pandemic_simulation.runner import population_for, run_ensemble
from pandemic_simulation.scenarios import Scenario

#: Search range of the transmissibility factor.
MIN_SCALE, MAX_SCALE = 1e-3, 1e3


def scale_transmission(rates: ContactRates, factor: float) -> ContactRates:
    """Multiply every per-contact probability by ``factor``, capping at 1."""
    return dataclasses.replace(
        rates,
        house=min(1.0, rates.house * factor),
        work=min(1.0, rates.work * factor),
        store=min(1.0, rates.store * factor),
        transport=min(1.0, rates.transport * factor),
    )


@dataclass(frozen=True)
class Calibration:
    target: float
    #: Factor applied to every per-contact probability.
    scale: float
    rates: ContactRates
    #: Initial reproduction number obtained with ``rates``, across runs.
    r_initial: Estimate
    #: Every ``(scale, mean r_initial)`` evaluated, in order.
    evaluations: tuple[tuple[float, float], ...]

    @property
    def converged(self) -> bool:
        return abs(self.r_initial.mean - self.target) <= 0.05 * self.target


def calibrate_transmission(
    scenario: Scenario,
    config: SimulationConfig,
    params: Mapping[str, Any],
    target: float,
    *,
    n_runs: int = 8,
    seed: int = 42,
    workers: int = 1,
    tolerance: float = 0.02,
    max_evaluations: int = 30,
    on_evaluation: Callable[[float, float], None] | None = None,
) -> Calibration:
    """Find the transmissibility factor giving an initial reproduction number of ``target``.

    The search stops when the mean over runs is within ``tolerance`` (relative)
    of the target. Precision is ultimately limited by the number of runs.
    """
    if not (math.isfinite(target) and target > 0):
        raise ConfigError(f"target must be a positive number, got {target!r}")
    if scenario.controls_rates:
        raise ConfigError(f"scenario {scenario.id} sets contact rates itself and cannot be calibrated")
    if config.n_days < config.disease.longest_infection + 10:
        raise ConfigError(
            f"calibration needs at least {config.disease.longest_infection + 10} simulated days "
            "to observe complete infections"
        )
    population = population_for(config, seed)
    evaluations: list[tuple[float, float]] = []
    cache: dict[float, Estimate] = {}

    def evaluate(scale: float) -> float:
        if scale not in cache:
            trial = dataclasses.replace(config, rates=scale_transmission(config.rates, scale))
            result = run_ensemble(
                scenario, trial, params, n_runs=n_runs, seed=seed, workers=workers, population=population
            )
            cache[scale] = estimate(result.outcomes["r_initial"])
            if cache[scale].n < n_runs:
                raise ConfigError(
                    f"with transmission x {scale:.4g}, the initial phase of the epidemic (until "
                    f"{INITIAL_PHASE:.0%} of the population is infected) did not end in time to be observed "
                    "in every run: simulate more days or seed more infections"
                )
            r = cache[scale].mean
            evaluations.append((scale, r))
            if on_evaluation is not None:
                on_evaluation(scale, r)
        return cache[scale].mean

    def gap(scale: float) -> float:
        return abs(cache[scale].mean - target)

    if config.initial_infections <= 0:
        raise ConfigError("calibration measures the spread from day 0: seed some infections")
    evaluate(1.0)
    # Bracket the target by doubling or halving the factor, then bisect in log space.
    if cache[1.0].mean < target:
        low, high = 1.0, 2.0
        while evaluate(high) < target and high < MAX_SCALE and len(evaluations) < max_evaluations:
            low, high = high, high * 2
    else:
        low, high = 0.5, 1.0
        while evaluate(low) > target and low > MIN_SCALE and len(evaluations) < max_evaluations:
            low, high = low / 2, low
    best = min(cache, key=gap)
    while gap(best) > tolerance * target and len(evaluations) < max_evaluations and high / low > 1 + 1e-6:
        middle = math.sqrt(low * high)
        if evaluate(middle) < target:
            low = middle
        else:
            high = middle
        best = min(cache, key=gap)

    return Calibration(
        target=target,
        scale=best,
        rates=scale_transmission(config.rates, best),
        r_initial=cache[best],
        evaluations=tuple(evaluations),
    )
