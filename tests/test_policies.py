"""Policy decisions, driven by hand-made day contexts."""

import dataclasses

import numpy as np
import pytest

from pandemic_simulation import policies
from pandemic_simulation.config import ContactRates, PopulationConfig, SimulationConfig
from pandemic_simulation.engine import DayContext
from pandemic_simulation.state import Status

from helpers import H, I, M, S, make_population, make_state


def context(population, statuses, *, rates=None, beds_per_1k=1.0, n_days=30, day=0, **state_kwargs):
    config = SimulationConfig(
        population=PopulationConfig(n_individuals=population.n_individuals),
        n_days=n_days,
        initial_infections=0,
        icu_beds_per_1k=beds_per_1k,
    )
    return DayContext(
        population=population,
        config=config,
        state=make_state(population, statuses, **state_kwargs),
        rng=np.random.default_rng(1),
        rates=rates or ContactRates(),
        day=day,
    )


def advance(policy, ctx, *, new_cases=0, hospitalized=None):
    """Simulate the end of ``ctx.day``, then move to the next day."""
    ctx.state.new_cases = new_cases
    if hospitalized is not None:
        ctx.state.status[:] = Status.HEALTHY
        ctx.state.status[:hospitalized] = Status.HOSPITALIZED
    policy.after_day(ctx)
    ctx.state.new_cases = 0
    ctx.day += 1


@pytest.fixture
def pop():
    return make_population([1] * 10)


class TestLoosenAfterQuietPeriod:
    def test_loosens_once_cases_stop_for_long_enough(self, pop):
        ctx = context(pop, [H] * 10)
        policy = policies.LoosenAfterQuietPeriod(quiet_days=2)
        start = ctx.rates
        for _ in range(2):
            advance(policy, ctx)
        assert ctx.rates == start
        advance(policy, ctx)
        assert ctx.rates == start.soften()

    def test_any_new_case_restarts_the_count(self, pop):
        ctx = context(pop, [H] * 10)
        policy = policies.LoosenAfterQuietPeriod(quiet_days=2)
        advance(policy, ctx)
        advance(policy, ctx)
        advance(policy, ctx, new_cases=1)
        advance(policy, ctx)
        assert ctx.rates == ContactRates()


class TestYoyo:
    def test_tightens_when_cases_threaten_capacity_and_respects_the_cooldown(self):
        pop = make_population([1] * 1000)
        ctx = context(pop, [H] * 1000, beds_per_1k=2.0)  # 2 beds
        policy = policies.YoyoLockdown(quiet_days=100, bed_factor=3, max_strength=1e9, min_days_between_changes=7)
        for _ in range(6):
            advance(policy, ctx, new_cases=10)
        assert ctx.rates == ContactRates()
        advance(policy, ctx, new_cases=10)
        assert ctx.rates == ContactRates().tighten()
        advance(policy, ctx, new_cases=10)
        assert ctx.rates == ContactRates().tighten()

    def test_never_tightens_beyond_the_maximum_strength(self):
        pop = make_population([1] * 1000)
        ctx = context(pop, [H] * 1000, beds_per_1k=2.0)
        policy = policies.YoyoLockdown(quiet_days=100, bed_factor=1, max_strength=ContactRates().lockdown_strength)
        for _ in range(20):
            advance(policy, ctx, new_cases=50)
        assert ctx.rates == ContactRates()

    def test_loosens_after_a_quiet_period(self, pop):
        ctx = context(pop, [H] * 10)
        policy = policies.YoyoLockdown(quiet_days=7, bed_factor=1, max_strength=10)
        for _ in range(8):
            advance(policy, ctx)
        assert ctx.rates == ContactRates().soften()


def test_weekly_contact_increase_compounds_and_saturates(pop):
    ctx = context(pop, [H] * 10, rates=ContactRates(work=0.5, store=0.1, transport=0.1, house=0.3))
    policy = policies.WeeklyContactIncrease(weekly_increase=1.0)
    for _ in range(15):
        advance(policy, ctx)
    assert ctx.rates.store == pytest.approx(0.4)  # doubled on days 7 and 14
    assert ctx.rates.work == 1.0  # capped
    assert ctx.rates.house == 0.3  # untouched


def test_rogue_citizens_only_pick_contagious_people(pop):
    ctx = context(pop, [I, I, H, H, M, S, H, H, H, H])
    policies.RogueCitizens(count=5, factor=3.0).after_day(ctx)
    assert ctx.state.behavior.tolist() == [3.0, 3.0] + [1.0] * 8


def test_rogue_neighborhoods_change_whole_blocks_once():
    pop = make_population([2, 2, 2])
    pop.house_positions[:] = [[0.01, 0.01], [0.012, 0.011], [0.9, 0.9]]
    ctx = context(pop, [H] * 6)
    policy = policies.RogueNeighborhoods(n_blocks=400, factor=2.0)  # every block of the 20x20 grid
    policy.before_day(ctx)
    ctx.day = 1
    policy.before_day(ctx)
    assert ctx.state.behavior.tolist() == [2.0] * 6


def test_imported_cases_infect_healthy_people_and_count_as_new(pop):
    ctx = context(pop, [H, H, M, M, M, M, M, M, M, M])
    policies.ImportedCases(per_day=5).before_day(ctx)
    assert ctx.state.status.tolist()[:2] == [I, I]
    assert ctx.state.new_cases == 2


class TestProgressiveUnlock:
    def test_starts_confined_and_reports_full_lockdown(self, pop):
        ctx = context(pop, [H] * 10)
        policy = policies.ProgressiveUnlock(relock=False)
        policy.before_day(ctx)
        assert ctx.rates == policies.CONFINED
        assert policy.lockdown_level(ctx) == 1.0

    def test_steps_up_every_two_weeks_while_hospitals_are_empty(self, pop):
        ctx = context(pop, [H] * 10)
        policy = policies.ProgressiveUnlock(relock=False)
        for _ in range(28):
            advance(policy, ctx, hospitalized=0)
        assert policy.progress == pytest.approx(0.4)
        policy.before_day(ctx)
        assert ctx.rates == ContactRates.interpolate(policies.CONFINED, policies.NORMAL_LIFE, 0.4)

    @pytest.mark.parametrize(("relock", "expected"), [(True, 0.0), (False, 0.2)])
    def test_relocks_only_when_asked_to(self, relock, expected):
        pop = make_population([1] * 1000)
        ctx = context(pop, [H] * 1000, beds_per_1k=1.0)
        policy = policies.ProgressiveUnlock(relock=relock)
        for _ in range(14):
            advance(policy, ctx, hospitalized=0)
        for _ in range(14):
            advance(policy, ctx, hospitalized=10)  # 10 patients, 1.9 needing one of the 1 ICU bed
        assert policy.progress == pytest.approx(expected)


def test_volunteers_are_young_healthy_adults_isolated_on_the_spot():
    pop = make_population([4] * 500, age=np.tile([25, 60, 10, 10], 500))
    ctx = context(pop, [H] * 2000)
    policies.VolunteerInfection(max_age=30).before_day(ctx)
    volunteers = np.flatnonzero(ctx.state.status == Status.ISOLATED)
    assert volunteers.size == 2  # one per thousand inhabitants
    assert (pop.age[volunteers] == 25).all()
    assert ctx._extras["volunteers"][0] == 2


class TestVaccination:
    def test_oldest_healthy_people_are_vaccinated_first(self):
        pop = make_population([1] * 1000, age=np.arange(1000) % 90)
        ctx = context(pop, [H] * 1000)
        policies.ElderlyFirstVaccination(daily_rate=0.01).before_day(ctx)
        vaccinated = np.flatnonzero(ctx.state.status == Status.IMMUNE)
        assert vaccinated.size == 10
        assert (pop.age[vaccinated] == 89).all()

    def test_the_last_healthy_people_are_vaccinated_when_fewer_than_the_quota(self):
        pop = make_population([1] * 1000)
        ctx = context(pop, [H] * 5 + [M] * 995)
        policies.ElderlyFirstVaccination(daily_rate=0.01).before_day(ctx)
        assert (ctx.state.status == Status.IMMUNE).all()

    def test_the_campaign_winds_down(self):
        pop = make_population([1] * 1000)
        policy = policies.ElderlyFirstVaccination(daily_rate=0.01, campaign_days=100)
        counts = []
        for day in (0, 50, 99, 100, 150):
            ctx = context(pop, [H] * 1000, n_days=200, day=day)
            policy.before_day(ctx)
            counts.append(int(ctx._extras["vaccinated"][day]))
        assert counts == [10, 5, 0, 0, 0]


def test_combined_policies_run_in_order_and_report_the_first_lockdown_level(pop):
    order = []

    @dataclasses.dataclass(eq=False)
    class Named(policies.Policy):
        name: str

        def before_day(self, ctx):
            order.append(self.name)

        def after_day(self, ctx):
            order.append(self.name.upper())

        def lockdown_level(self, ctx):
            return {"a": 0.1, "b": 0.2}[self.name]

    ctx = context(pop, [H] * 10)
    combined = policies.Combined((Named("a"), Named("b")))
    combined.before_day(ctx)
    combined.after_day(ctx)
    assert order == ["a", "b", "A", "B"]
    assert combined.lockdown_level(ctx) == 0.1
    with pytest.raises(ValueError, match="at least one"):
        policies.Combined(())
