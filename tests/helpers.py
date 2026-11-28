"""Hand-built towns and states, so unit tests can reason about exact outcomes."""

from __future__ import annotations

from collections.abc import Sequence

import numpy as np

from pandemic_simulation import demographics as demo
from pandemic_simulation.config import ContactRates, DiseaseConfig, PopulationConfig
from pandemic_simulation.population import Population
from pandemic_simulation.state import Durations, EpidemicState, Status

#: Rates with every transmission switched off; tests turn on what they need.
NO_CONTACT = ContactRates(remote_work=0.0, store_preference=1.0, house=0.0, work=0.0, store=0.0, transport=0.0)


def make_population(
    house_sizes: Sequence[int],
    *,
    workplace_of: Sequence[int] | None = None,
    behavior: Sequence[float] | float = 1.0,
    age: Sequence[int] | int = 40,
    house_stores: Sequence[Sequence[int]] | None = None,
    transport: dict[int, Sequence[int]] | None = None,
    transport_contact_cap: int = 10,
    fatality: float | None = None,
    hospitalization: float | None = None,
    symptomatic: float | None = None,
) -> Population:
    """A town with the given household sizes. Unless told otherwise nobody works,
    everyone shops at store 0, and rates follow the age tables."""
    sizes = np.asarray(house_sizes, dtype=np.int64)
    n = int(sizes.sum())
    house_indptr = np.r_[0, np.cumsum(sizes)].astype(np.int64)
    house_of = np.repeat(np.arange(sizes.size), sizes)
    rank = np.arange(n) - house_indptr[house_of]
    ages = np.broadcast_to(np.asarray(age, dtype=np.int64), n).copy()

    wp = np.full(n, -1, dtype=np.int64) if workplace_of is None else np.asarray(workplace_of, dtype=np.int64)
    n_wp = int(wp.max()) + 1 if (wp >= 0).any() else 0
    workers = np.flatnonzero(wp >= 0)
    order = np.argsort(wp[workers], kind="stable")
    wp_indptr = np.r_[0, np.cumsum(np.bincount(wp[workers], minlength=n_wp))].astype(np.int64)

    stores = np.zeros((sizes.size, 1), dtype=np.int64) if house_stores is None else np.asarray(house_stores)
    contacts = transport or {}
    t_indptr = np.r_[0, np.cumsum([len(contacts.get(i, ())) for i in range(n)])].astype(np.int64)
    t_contacts = np.array([c for i in range(n) for c in contacts.get(i, ())], dtype=np.int64)

    def rate(fixed: float | None, table: np.ndarray) -> np.ndarray:
        return np.full(n, fixed) if fixed is not None else demo.rate_by_age(table, ages)

    return Population(
        config=PopulationConfig(n_individuals=max(n, 2), transport_contact_cap=transport_contact_cap),
        house_of=house_of,
        house_indptr=house_indptr,
        house_positions=np.zeros((sizes.size, 2)),
        age=ages,
        is_adult=rank < 2,
        behavior=np.broadcast_to(np.asarray(behavior, dtype=np.float64), n).copy(),
        infection_fatality=rate(fatality, demo.INFECTION_FATALITY_BY_DECADE),
        hospitalization_risk=rate(hospitalization, demo.HOSPITALIZATION_BY_DECADE),
        symptomatic_fraction=rate(symptomatic, demo.SYMPTOMATIC_BY_DECADE),
        workplace_of=wp,
        workplace_indptr=wp_indptr,
        workplace_members=workers[order],
        workplace_positions=np.zeros((n_wp, 2)),
        store_positions=np.zeros((int(stores.max()) + 1, 2)),
        house_stores=stores,
        transport_indptr=t_indptr,
        transport_contacts=t_contacts,
    )


def make_state(
    population: Population,
    statuses: Sequence[Status | int],
    *,
    contagious: bool = True,
    symptomatic: bool = True,
    severe: bool = False,
    day: int = 10,
    infected_days_ago: int | None = None,
    latent: int = 3,
    presymptomatic: int = 2,
    hospitalization: int = 50,
    hospital_stay: int = 10,
    recovery: int = 60,
    immunity: int = 500,
    disease: DiseaseConfig | None = None,
) -> EpidemicState:
    """A state on day ``day`` with the given statuses and the same delays for everyone.

    Carriers were infected ``infected_days_ago`` days ago (by default: just
    enough to be contagious, or today when ``contagious`` is False), and are
    symptomatic but not severe unless told otherwise. No transition falls due
    unless a test asks for it.
    """
    n = population.n_individuals
    state = EpidemicState.initial(population, disease or DiseaseConfig(), 0, np.random.default_rng(0))
    status = np.asarray(statuses, dtype=np.int8)
    assert status.size == n, f"expected {n} statuses, got {status.size}"
    state.status[:] = status

    def full(value: int) -> np.ndarray:
        return np.full(n, value, dtype=np.int64)

    state.durations = Durations(
        latent=full(latent),
        presymptomatic=full(presymptomatic),
        hospitalization=full(hospitalization),
        hospital_stay=full(hospital_stay),
        recovery=full(recovery),
        immunity=full(immunity),
    )
    state.day = day
    carriers = np.isin(status, (Status.INFECTED, Status.ISOLATED, Status.HOSPITALIZED))
    ago = infected_days_ago if infected_days_ago is not None else (latent if contagious else 0)
    state.infected_on[carriers] = day - ago
    state.symptomatic[carriers] = symptomatic
    state.severe[carriers] = severe
    state.recovered_on[status == Status.IMMUNE] = day
    return state


H, I, M, D, P, S = (Status.HEALTHY, Status.INFECTED, Status.IMMUNE, Status.DEAD, Status.HOSPITALIZED, Status.ISOLATED)
