"""One day of transmission and disease progression, fully vectorised.

Transmission model
------------------
Every place (house, workplace, store, commute) produces *exposures*: pairs of
a contagious individual ``j`` and someone ``i`` they meet, with a per-contact
infection probability. Exposures are independent, so a susceptible ``i``
escapes infection with probability ``prod_j (1 - p_ij)``. A single contact
with probability ``p`` therefore infects with probability ``p``, and every
additional contagious contact can only add risk.

The infector's infectiousness (behaviour, reduced for asymptomatic cases)
scales every exposure; the susceptible's behaviour also scales exposures
wherever they choose how close to get to strangers (work, stores).

Each infection is attributed to one of the exposures that could have caused
it, with probability proportional to that exposure's share of the infection
hazard ``-log(1 - p)``. This builds the transmission tree used for
reproduction numbers and generation intervals.
"""

from __future__ import annotations

import numpy as np

from pandemic_simulation._arrays import BoolArray, FloatArray, IntArray, csr_from_groups, expand_ranges
from pandemic_simulation._arrays import rank_within_groups as _rank_within_groups
from pandemic_simulation.config import ContactRates, DiseaseConfig
from pandemic_simulation.population import Population
from pandemic_simulation.state import CARRIER_STATUSES, EpidemicState, Place, Status

#: Probabilities are capped just below 1 when converted to hazards.
_MAX_P = 1.0 - 1e-12


def apply_exposures(
    state: EpidemicState,
    sources: IntArray,
    targets: IntArray,
    probabilities: FloatArray,
    rng: np.random.Generator,
    place: Place,
) -> int:
    """Draw infections from independent exposures ``source -> target``; return the number of new cases."""
    healthy = state.status[targets] == Status.HEALTHY
    sources, targets, probabilities = sources[healthy], targets[healthy], probabilities[healthy]
    if targets.size == 0:
        return 0
    hazard = -np.log1p(-np.clip(probabilities, 0.0, _MAX_P))
    exposed, slot = np.unique(targets, return_inverse=True)
    total = np.bincount(slot, weights=hazard, minlength=exposed.size)
    infected = rng.random(exposed.size) < -np.expm1(-total)
    if not infected.any():
        return 0

    # Attribute each infection to one exposure, proportionally to its hazard.
    rows = np.flatnonzero(infected[slot])
    rows = rows[np.argsort(slot[rows], kind="stable")]
    groups = slot[rows]
    cumulative = np.cumsum(hazard[rows])
    group_end = np.flatnonzero(np.r_[groups[1:] != groups[:-1], True])
    group_start = np.r_[0, group_end[:-1] + 1]
    before = np.where(group_start > 0, cumulative[np.maximum(group_start - 1, 0)], 0.0)
    threshold = before + rng.random(group_end.size) * (cumulative[group_end] - before)
    chosen = np.minimum(np.searchsorted(cumulative, threshold, side="right"), group_end)
    return state.infect(targets[rows[chosen]], rng, place, state.episode[sources[rows[chosen]]])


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
    sources = infectors[owner]
    return apply_exposures(state, sources, targets, rates.house * state.infectiousness(sources), rng, Place.HOUSE)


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
    probabilities = rates.transport * state.infectiousness(sources)
    return apply_exposures(state, sources, targets, probabilities, rng, Place.TRANSPORT)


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
    probabilities = rates.work * state.infectiousness(sources) * state.behavior[targets]
    return apply_exposures(state, sources, targets, probabilities, rng, Place.WORK)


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
    probabilities = rates.store * state.infectiousness(sources) * state.behavior[targets]
    return apply_exposures(state, sources, targets, probabilities, rng, Place.STORE)


def progress_disease(
    population: Population,
    state: EpidemicState,
    disease: DiseaseConfig,
    icu_beds: float,
    rng: np.random.Generator,
) -> None:
    """Apply the transitions that fall due at the end of ``state.day``.

    A delay of ``d`` days for an individual infected on day ``t`` ends at the
    end of day ``t + d - 1``, so its effect shows from day ``t + d``. In order:

    1. symptomatic cases self-isolate at symptom onset, with probability
       ``isolation_compliance``;
    2. severe cases are admitted to hospital (isolated or not); their infected
       household members isolate;
    3. hospital patients reach the end of their stay and die with their
       in-hospital fatality, multiplied by the pressure on intensive care
       (ICU demand over ICU beds) once it is saturated; others are
       discharged immune;
    4. cases that were never hospitalised recover;
    5. immunity wanes.
    """
    status = state.status
    durations = state.durations
    elapsed = state.day + 1 - state.infected_on
    # Selected before today's recoveries, whose immunity starts tomorrow.
    waning = (status == Status.IMMUNE) & (state.day + 1 - state.recovered_on >= durations.immunity)
    icu_demand = disease.icu_fraction * np.count_nonzero(status == Status.HOSPITALIZED)
    icu_pressure = max(1.0, float(icu_demand) / icu_beds)

    onset = (status == Status.INFECTED) & state.symptomatic & (elapsed == durations.latent + durations.presymptomatic)
    status[onset & (rng.random(status.size) < disease.isolation_compliance)] = Status.ISOLATED

    admitted = np.flatnonzero(
        state.has(Status.INFECTED, Status.ISOLATED) & state.severe & (elapsed == durations.hospitalization)
    )
    status[admitted] = Status.HOSPITALIZED
    family = np.isin(population.house_of, population.house_of[admitted])
    status[family & (status == Status.INFECTED)] = Status.ISOLATED

    leaving = np.flatnonzero(
        (status == Status.HOSPITALIZED) & (elapsed == durations.hospitalization + durations.hospital_stay)
    )
    dies = rng.random(leaving.size) < state.p_death_in_hospital[leaving] * icu_pressure
    status[leaving[dies]] = Status.DEAD
    state.recover(leaving[~dies])

    recovering = np.flatnonzero(state.has(*CARRIER_STATUSES) & ~state.severe & (elapsed == durations.recovery))
    state.recover(recovering)

    waned = np.flatnonzero(waning)
    status[waned] = Status.HEALTHY
    state.infected_on[waned] = -1
    state.symptomatic[waned] = False
    state.severe[waned] = False
