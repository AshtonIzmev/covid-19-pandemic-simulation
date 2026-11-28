"""One day of transmission and disease progression, fully vectorised.

Transmission model
------------------
Every place (house, workplace, store, commute) produces *exposures*: pairs of
a contagious individual ``j`` and someone ``i`` they meet, with a per-contact
infection probability. Exposures are independent, so a susceptible ``i``
escapes infection with probability ``prod_j (1 - p_ij)``. A single contact
with probability ``p`` therefore infects with probability ``p``, and every
additional contagious contact can only add risk.

Behaviour (``> 1`` is riskier) scales those probabilities: the infector's
everywhere, the susceptible's wherever they choose how close to get to
strangers (work, stores).
"""

from __future__ import annotations

import numpy as np

from pandemic_simulation._arrays import BoolArray, FloatArray, IntArray, csr_from_groups, expand_ranges
from pandemic_simulation._arrays import rank_within_groups as _rank_within_groups
from pandemic_simulation.config import ContactRates, DiseaseConfig
from pandemic_simulation.population import Population
from pandemic_simulation.state import CARRIER_STATUSES, EpidemicState, Status


def apply_exposures(
    state: EpidemicState, targets: IntArray, probabilities: FloatArray, rng: np.random.Generator
) -> int:
    """Draw infections from independent exposures; return the number of new cases."""
    healthy = state.status[targets] == Status.HEALTHY
    targets, probabilities = targets[healthy], probabilities[healthy]
    if targets.size == 0:
        return 0
    exposed, slot = np.unique(targets, return_inverse=True)
    with np.errstate(divide="ignore"):  # p == 1 gives log(0) = -inf, i.e. certain infection
        log_escape = np.bincount(slot, weights=np.log1p(-np.clip(probabilities, 0.0, 1.0)), minlength=exposed.size)
    infected = exposed[rng.random(exposed.size) < -np.expm1(log_escape)]
    return state.infect(infected)


def _contacts_in_groups(
    infectors: IntArray, infector_groups: IntArray, indptr: IntArray, members: IntArray
) -> tuple[IntArray, IntArray]:
    """Every (infector, member) pair sharing a group, groups given in CSR form."""
    starts = indptr[infector_groups]
    positions, owner = expand_ranges(starts, indptr[infector_groups + 1] - starts)
    return infectors[owner], members[positions]


def propagate_in_houses(
    population: Population, state: EpidemicState, rates: ContactRates, rng: np.random.Generator
) -> int:
    infectors = np.flatnonzero(state.contagious())
    houses = population.house_of[infectors]
    starts = population.house_indptr[houses]
    targets, owner = expand_ranges(starts, population.house_indptr[houses + 1] - starts)
    probabilities = rates.house * state.behavior[infectors[owner]]
    return apply_exposures(state, targets, probabilities, rng)


def draw_commuters(
    population: Population, state: EpidemicState, rates: ContactRates, rng: np.random.Generator
) -> BoolArray:
    """Workers who leave home today. Riskier behaviour makes staying home less likely.

    Isolated, hospitalised and dead individuals do not go anywhere.
    """
    able = population.is_worker & ~state.has(Status.ISOLATED, Status.HOSPITALIZED, Status.DEAD)
    goes: BoolArray = able & (rng.random(state.n_individuals) < (1.0 - rates.remote_work) * state.behavior)
    return goes


def propagate_in_transport(
    population: Population,
    state: EpidemicState,
    rates: ContactRates,
    commuting: BoolArray,
    rng: np.random.Generator,
) -> int:
    """Each contagious commuter meets up to ``transport_contact_cap`` of their usual
    fellow commuters, among those who commute today."""
    infectors = np.flatnonzero(state.contagious() & commuting)
    sources, targets = _contacts_in_groups(
        infectors, infectors, population.transport_indptr, population.transport_contacts
    )
    on_board = commuting[targets]
    sources, targets = sources[on_board], targets[on_board]
    met = _rank_within_groups(sources, rng.random(sources.size)) < population.config.transport_contact_cap
    sources, targets = sources[met], targets[met]
    return apply_exposures(state, targets, rates.transport * state.behavior[sources], rng)


def propagate_in_workplaces(
    population: Population,
    state: EpidemicState,
    rates: ContactRates,
    commuting: BoolArray,
    rng: np.random.Generator,
) -> int:
    infectors = np.flatnonzero(state.contagious() & commuting)
    sources, targets = _contacts_in_groups(
        infectors, population.workplace_of[infectors], population.workplace_indptr, population.workplace_members
    )
    present = commuting[targets]
    sources, targets = sources[present], targets[present]
    probabilities = rates.work * state.behavior[sources] * state.behavior[targets]
    return apply_exposures(state, targets, probabilities, rng)


def draw_shoppers(
    population: Population, state: EpidemicState, rates: ContactRates, rng: np.random.Generator
) -> tuple[IntArray, IntArray]:
    """One able adult per household goes shopping. Returns ``(shoppers, stores)``.

    Households try their nearest store first and move on to the next one with
    probability ``1 - store_preference / behavior``, falling back to the
    farthest of their candidate stores.
    """
    able = np.flatnonzero(population.is_adult & ~state.has(Status.ISOLATED, Status.HOSPITALIZED, Status.DEAD))
    houses = population.house_of[able]
    first_of_house = _rank_within_groups(houses, rng.random(able.size)) == 0
    shoppers, houses = able[first_of_house], houses[first_of_house]

    choices = population.house_stores.shape[1]
    stay = np.clip(rates.store_preference / state.behavior[shoppers], 0.0, 1.0)
    rank = np.full(shoppers.size, choices - 1, dtype=np.int64)
    can_stay = stay > 0
    rank[can_stay] = np.minimum(rng.geometric(stay[can_stay]) - 1, choices - 1)
    return shoppers, population.house_stores[houses, rank]


def propagate_in_stores(
    population: Population, state: EpidemicState, rates: ContactRates, rng: np.random.Generator
) -> int:
    shoppers, stores = draw_shoppers(population, state, rates, rng)
    contagious = state.contagious()[shoppers]
    indptr, order = csr_from_groups(stores, population.n_stores)
    sources, targets = _contacts_in_groups(shoppers[contagious], stores[contagious], indptr, shoppers[order])
    probabilities = rates.store * state.behavior[sources] * state.behavior[targets]
    return apply_exposures(state, targets, probabilities, rng)


def progress_disease(
    population: Population,
    state: EpidemicState,
    disease: DiseaseConfig,
    available_beds: float,
    rng: np.random.Generator,
) -> None:
    """Advance every disease clock by one day and apply the transitions that fall due.

    A clock set to ``d`` days runs out at the end of the ``d``-th day it runs,
    so every delay counts from the day of infection ``t``: with an incubation
    of ``d`` days an individual is contagious from day ``t + d``, and with a
    hospitalisation (or outcome) delay of ``d`` days the change shows from day
    ``t + d``. In order:

    1. infected individuals whose hospitalisation day has come may be
       hospitalised; their infected household members then isolate;
    2. other infected individuals self-isolate at a daily rate proportional to
       how symptomatic their age group is;
    3. carriers whose outcome day has come die or recover. Hospitalised
       patients die more often once intensive care is saturated;
    4. immunity wanes, and individuals who lose it become susceptible again.
    """
    status = state.status
    # Recoveries of today start their immunity tomorrow: select who wanes first.
    immune = np.flatnonzero(status == Status.IMMUNE)
    icu_pressure = max(1.0, float(np.count_nonzero(status == Status.HOSPITALIZED)) / available_beds)

    carriers = state.has(*CARRIER_STATUSES)
    state.days_to_contagious[carriers] -= 1
    state.days_to_hospital[carriers] -= 1
    state.days_to_outcome[carriers] -= 1

    due = np.flatnonzero((status == Status.INFECTED) & (state.days_to_hospital == 0))
    risk = population.hospitalization_rate[due] * disease.hospitalization_multiplier
    hospitalized = due[rng.random(due.size) < risk]
    status[hospitalized] = Status.HOSPITALIZED
    family = np.isin(population.house_of, population.house_of[hospitalized])
    status[family & (status == Status.INFECTED)] = Status.ISOLATED

    infected = np.flatnonzero(status == Status.INFECTED)
    daily_rate = population.symptom_rate[infected] * disease.hospitalization_multiplier
    status[infected[rng.random(infected.size) * state.durations[2][infected] < daily_rate]] = Status.ISOLATED

    deciding = np.flatnonzero(state.has(*CARRIER_STATUSES) & (state.days_to_outcome == 0))
    fatality = population.mortality_rate[deciding] * disease.mortality_multiplier
    fatality = np.where(status[deciding] == Status.HOSPITALIZED, fatality * icu_pressure, fatality)
    dies = rng.random(deciding.size) < fatality
    status[deciding[dies]] = Status.DEAD
    status[deciding[~dies]] = Status.IMMUNE

    state.days_of_immunity[immune] -= 1
    waned = immune[state.days_of_immunity[immune] <= 0]
    status[waned] = Status.HEALTHY
    state.reset_clocks(waned)
