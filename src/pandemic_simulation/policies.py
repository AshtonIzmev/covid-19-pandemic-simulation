"""Reusable interventions. Scenarios are assembled from these."""

from __future__ import annotations

import dataclasses
from dataclasses import dataclass, field

import numpy as np

from pandemic_simulation.config import ContactRates
from pandemic_simulation.engine import DayContext, Policy
from pandemic_simulation.state import Place, Status

#: Daily share of the population vaccinated in Morocco in early 2021.
MOROCCAN_DAILY_VACCINATION_RATE = 0.00428


class NoIntervention(Policy):
    """Contact rates stay as configured for the whole run."""


@dataclass(eq=False)
class Combined(Policy):
    """Apply several policies in order. The first one reports the lockdown level."""

    policies: tuple[Policy, ...]

    def __post_init__(self) -> None:
        if not self.policies:
            raise ValueError("Combined needs at least one policy")

    def before_day(self, ctx: DayContext) -> None:
        for policy in self.policies:
            policy.before_day(ctx)

    def after_day(self, ctx: DayContext) -> None:
        for policy in self.policies:
            policy.after_day(ctx)

    def lockdown_level(self, ctx: DayContext) -> float:
        return self.policies[0].lockdown_level(ctx)


@dataclass(eq=False)
class LoosenAfterQuietPeriod(Policy):
    """Loosen the lockdown one step every time more than ``quiet_days`` days pass without a new case."""

    quiet_days: float
    _quiet: int = field(default=0, init=False)

    def after_day(self, ctx: DayContext) -> None:
        self._quiet = self._quiet + 1 if ctx.new_cases_today == 0 else 0
        if self._quiet > self.quiet_days:
            self._quiet = 0
            ctx.rates = ctx.rates.soften()


@dataclass(eq=False)
class YoyoLockdown(Policy):
    """Loosen after more than ``quiet_days`` days without a case, tighten again when daily
    cases threaten hospital capacity.

    At most one change per ``min_days_between_changes``; tightening stops once
    the lockdown strength reaches ``max_strength``.
    """

    quiet_days: float
    bed_factor: float
    max_strength: float
    min_days_between_changes: int = 7
    _quiet: int = field(default=0, init=False)
    _since_change: int = field(default=0, init=False)

    def after_day(self, ctx: DayContext) -> None:
        self._since_change += 1
        self._quiet = self._quiet + 1 if ctx.new_cases_today == 0 else 0
        settled = self._since_change >= self.min_days_between_changes
        if self._quiet > self.quiet_days and settled:
            self._quiet = self._since_change = 0
            ctx.rates = ctx.rates.soften()
        elif (
            settled
            and ctx.new_cases_today >= ctx.config.icu_beds * self.bed_factor
            and ctx.rates.lockdown_strength < self.max_strength
        ):
            self._since_change = 0
            ctx.rates = ctx.rates.tighten()


@dataclass(eq=False)
class WeeklyContactIncrease(Policy):
    """Outside-home transmission grows by ``weekly_increase`` (a fraction) every week."""

    weekly_increase: float

    def after_day(self, ctx: DayContext) -> None:
        if ctx.day > 0 and ctx.day % 7 == 0:
            factor = 1.0 + self.weekly_increase
            r = ctx.rates
            ctx.rates = dataclasses.replace(
                r,
                work=min(1.0, r.work * factor),
                store=min(1.0, r.store * factor),
                transport=min(1.0, r.transport * factor),
            )


@dataclass(eq=False)
class RogueCitizens(Policy):
    """Every day, ``count`` contagious individuals start behaving ``factor`` times more riskily."""

    count: int
    factor: float

    def after_day(self, ctx: DayContext) -> None:
        contagious = np.flatnonzero(ctx.state.contagious())
        if contagious.size:
            rogues = ctx.rng.choice(contagious, size=min(self.count, contagious.size), replace=False)
            ctx.state.behavior[rogues] *= self.factor


@dataclass(eq=False)
class RogueNeighborhoods(Policy):
    """Everyone living in ``n_blocks`` random city blocks behaves ``factor`` times more riskily."""

    n_blocks: int
    factor: float

    def before_day(self, ctx: DayContext) -> None:
        if ctx.day != 0:
            return
        grid = ctx.population.config.grid_blocks
        blocks = np.minimum((ctx.population.house_positions * grid).astype(np.int64), grid - 1)
        block_id = blocks[:, 0] * grid + blocks[:, 1]
        chosen = ctx.rng.choice(grid * grid, size=min(self.n_blocks, grid * grid), replace=False)
        rogue_houses = np.isin(block_id, chosen)
        ctx.state.behavior[rogue_houses[ctx.population.house_of]] *= self.factor


@dataclass(eq=False)
class ImportedCases(Policy):
    """``per_day`` healthy individuals are infected from outside the town every day."""

    per_day: int

    # Infections are added before the day so that their first end-of-day
    # transitions are checked, like those of infections caught in town.
    def before_day(self, ctx: DayContext) -> None:
        healthy = np.flatnonzero(ctx.state.status == Status.HEALTHY)
        if healthy.size:
            chosen = ctx.rng.choice(healthy, size=min(self.per_day, healthy.size), replace=False)
            ctx.state.infect(chosen, ctx.rng, Place.IMPORTED)


#: Contact rates under full lockdown and back to normal life (scenarios 7 and 8).
CONFINED = ContactRates(remote_work=0.98, store_preference=0.95, house=0.5, work=0.01, store=0.02, transport=0.01)
NORMAL_LIFE = ContactRates(remote_work=0.58, store_preference=0.30, house=0.5, work=0.05, store=0.1, transport=0.05)


@dataclass(eq=False)
class ProgressiveUnlock(Policy):
    """Lift the lockdown in steps while hospitals are empty; optionally step back once intensive care is saturated.

    Contact rates are interpolated between ``confined`` and ``normal``. The
    reported lockdown level is ``1 - progress``.
    """

    relock: bool
    confined: ContactRates = CONFINED
    normal: ContactRates = NORMAL_LIFE
    step: float = 0.2
    min_days_between_changes: int = 14
    progress: float = field(default=0.0, init=False)
    _since_change: int = field(default=0, init=False)

    def before_day(self, ctx: DayContext) -> None:
        ctx.rates = ContactRates.interpolate(self.confined, self.normal, self.progress)

    def after_day(self, ctx: DayContext) -> None:
        self._since_change += 1
        if self._since_change < self.min_days_between_changes:
            return
        if ctx.hospitalized == 0:
            self._since_change = 0
            self.progress = min(1.0, self.progress + self.step)
        elif self.relock and ctx.icu_demand >= ctx.config.icu_beds:
            self._since_change = 0
            self.progress = max(0.0, self.progress - self.step)

    def lockdown_level(self, ctx: DayContext) -> float:
        return 1.0 - self.progress


@dataclass(eq=False)
class VolunteerInfection(Policy):
    """Deliberately infect a few young adult volunteers every day, in isolation.

    Volunteers (adults no older than ``max_age``) are infected and isolated at
    once, so they build immunity without infecting anyone. The daily number is
    one per thousand inhabitants, recorded in the ``volunteers`` series.
    """

    max_age: int

    def before_day(self, ctx: DayContext) -> None:
        pop = ctx.population
        eligible = np.flatnonzero((ctx.state.status == Status.HEALTHY) & pop.is_adult & (pop.age <= self.max_age))
        n = min(eligible.size, pop.n_individuals // 1000)
        volunteers = ctx.rng.choice(eligible, size=n, replace=False)
        ctx.state.infect(volunteers, ctx.rng, Place.VOLUNTEER)
        ctx.state.status[volunteers] = Status.ISOLATED
        ctx.record("volunteers", n)


@dataclass(eq=False)
class ElderlyFirstVaccination(Policy):
    """Vaccinate the oldest healthy individuals first, at a rate that winds down to zero.

    On day ``d`` the campaign immunises ``daily_rate * (1 - d / campaign_days)``
    of the population.
    """

    daily_rate: float
    campaign_days: int = 100

    def before_day(self, ctx: DayContext) -> None:
        ctx.record("vaccinated", self._vaccinate(ctx))

    def _vaccinate(self, ctx: DayContext) -> int:
        if ctx.day > self.campaign_days:
            return 0
        n = int(ctx.population.n_individuals * self.daily_rate * (1 - ctx.day / self.campaign_days))
        healthy = np.flatnonzero(ctx.state.status == Status.HEALTHY)
        n = min(n, healthy.size)
        if n <= 0:
            return 0
        oldest_first = healthy[np.argsort(-ctx.population.age[healthy], kind="stable")]
        ctx.state.immunize(oldest_first[:n])
        return n
