"""The day loop: places, then disease progression, with policy hooks around them."""

from __future__ import annotations

import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field

import numpy as np

from pandemic_simulation import analysis, dynamics
from pandemic_simulation._arrays import FloatArray
from pandemic_simulation.config import ContactRates, SimulationConfig
from pandemic_simulation.population import Population
from pandemic_simulation.results import METRICS, RunResult
from pandemic_simulation.state import EpidemicState, Place, Status

#: Daily infection series by place; imported and deliberate infections are grouped as "other".
_PLACE_SERIES = {
    Place.HOUSE: "infections_house",
    Place.TRANSPORT: "infections_transport",
    Place.WORK: "infections_work",
    Place.STORE: "infections_store",
    Place.IMPORTED: "infections_other",
    Place.VOLUNTEER: "infections_other",
}

#: Days of the week (0 is Monday) on which people shop instead of commuting.
WEEKEND = (5, 6)


@dataclass(eq=False)
class DayContext:
    """What a policy can see and change on a given day."""

    population: Population
    config: SimulationConfig
    state: EpidemicState
    rng: np.random.Generator
    #: Contact rates in force; a policy changes them by assigning a new value.
    rates: ContactRates
    day: int = 0
    _extras: dict[str, FloatArray] = field(default_factory=dict)

    @property
    def is_weekend(self) -> bool:
        return self.day % 7 in WEEKEND

    @property
    def hospitalized(self) -> int:
        return self.state.count(Status.HOSPITALIZED)

    @property
    def icu_demand(self) -> float:
        """Hospitalised patients who need intensive care."""
        return self.config.disease.icu_fraction * self.hospitalized

    @property
    def new_cases_today(self) -> int:
        return self.state.new_cases

    def record(self, name: str, value: float) -> None:
        """Record a scenario-specific daily value, returned in :attr:`RunResult.extras`."""
        if name in METRICS:
            raise ValueError(f"{name!r} is a built-in metric")
        self._extras.setdefault(name, np.zeros(self.config.n_days))[self.day] = value


class Policy:
    """Interventions applied around each simulated day. The default does nothing.

    A policy instance holds the state of one run (counters, current lockdown
    level), so a fresh one is created for every run.
    """

    def before_day(self, ctx: DayContext) -> None:
        """Called before any contact happens. Infect or vaccinate here, not in :meth:`after_day`:
        the day's disease transitions have already been checked by then."""

    def after_day(self, ctx: DayContext) -> None:
        """Called once the day's infections and disease transitions are done."""

    def lockdown_level(self, ctx: DayContext) -> float:
        """Lockdown intensity reported in the ``lockdown`` series."""
        return ctx.rates.lockdown_strength


class _Profiler:
    def __init__(self, enabled: bool) -> None:
        self.enabled = enabled
        self.totals: dict[str, float] = {}

    @contextmanager
    def step(self, name: str) -> Iterator[None]:
        if not self.enabled:
            yield
            return
        start = time.perf_counter()
        yield
        self.totals[name] = self.totals.get(name, 0.0) + time.perf_counter() - start


def simulate(
    population: Population,
    config: SimulationConfig,
    policy: Policy,
    rng: np.random.Generator,
    *,
    record_history: bool = False,
    record_transmissions: bool = False,
    profile: bool = False,
    on_day: Callable[[int], None] | None = None,
) -> RunResult:
    """Run one simulation and return its daily series and outcomes.

    On working days, people meet at home, while commuting and at work. On
    weekends they meet at home and in grocery stores.
    """
    if population.config != config.population:
        raise ValueError("the population was not built from config.population")
    state = EpidemicState.initial(population, config.disease, config.initial_infections, rng)
    ctx = DayContext(population=population, config=config, state=state, rng=rng, rates=config.rates)
    series = {name: np.zeros(config.n_days) for name in METRICS}
    history = np.empty((config.n_days, population.n_individuals), dtype=np.int8) if record_history else None
    profiler = _Profiler(profile)

    for day in range(config.n_days):
        ctx.day = state.day = day
        with profiler.step("policy"):
            policy.before_day(ctx)
        with profiler.step("houses"):
            dynamics.propagate_in_houses(population, state, ctx.rates, rng)
        if ctx.is_weekend:
            with profiler.step("stores"):
                dynamics.propagate_in_stores(population, state, ctx.rates, rng)
        else:
            commuting = dynamics.draw_commuters(population, state, ctx.rates, rng)
            with profiler.step("transport"):
                dynamics.propagate_in_transport(population, state, ctx.rates, commuting, rng)
            with profiler.step("workplaces"):
                dynamics.propagate_in_workplaces(population, state, ctx.rates, commuting, rng)
        with profiler.step("disease"):
            dynamics.progress_disease(population, state, config.disease, config.icu_beds, rng)
        with profiler.step("policy"):
            policy.after_day(ctx)
            lockdown = policy.lockdown_level(ctx)

        _record_day(series, day, state, lockdown)
        if history is not None:
            history[day] = state.status
        if on_day is not None:
            on_day(day)

    log = state.log.arrays()
    _add_transmission_series(series, log, config)
    outcomes = analysis.run_outcomes(
        series,
        _transmission_scalars(log, population.n_individuals, config),
        population.n_individuals,
        config.icu_beds,
        config.disease.icu_fraction,
    )
    return RunResult(
        series=series,
        outcomes=outcomes,
        extras=dict(ctx._extras),
        timings=profiler.totals,
        history=history,
        transmissions=log if record_transmissions else None,
    )


def _add_transmission_series(
    series: dict[str, FloatArray], log: dict[str, np.ndarray], config: SimulationConfig
) -> None:
    for place, name in _PLACE_SERIES.items():
        mine = log["place"] == place
        series[name] += np.bincount(log["day"][mine], minlength=config.n_days)[: config.n_days]
    offspring = analysis.offspring_counts(log["source_episode"])
    series["r_effective"] = analysis.cohort_reproduction(
        log["day"], offspring, config.n_days, config.disease.longest_infection
    )


def _transmission_scalars(log: dict[str, np.ndarray], n_individuals: int, config: SimulationConfig) -> dict[str, float]:
    offspring = analysis.offspring_counts(log["source_episode"])
    return {
        "infections_total": float(log["day"].size),
        "r_initial": analysis.initial_reproduction(
            log["day"], offspring, n_individuals, config.n_days, config.disease.longest_infection
        ),
        "generation_interval": analysis.generation_interval(
            log["day"], log["source_episode"], config.n_days, config.disease.longest_infection
        ),
    }


def _record_day(series: dict[str, FloatArray], day: int, state: EpidemicState, lockdown: float) -> None:
    counts = np.bincount(state.status, minlength=len(Status))
    contagious = int(np.count_nonzero(state.contagious()))
    new_cases = state.take_new_cases()
    series["healthy"][day] = counts[Status.HEALTHY]
    series["infected"][day] = counts[Status.INFECTED]
    series["hospitalized"][day] = counts[Status.HOSPITALIZED]
    series["dead"][day] = counts[Status.DEAD]
    series["immune"][day] = counts[Status.IMMUNE]
    series["isolated"][day] = counts[Status.ISOLATED]
    series["contagious"][day] = contagious
    series["new_cases"][day] = new_cases
    series["lockdown"][day] = lockdown
