"""Hand-built towns and states, so unit tests can reason about exact outcomes."""

from __future__ import annotations

from collections.abc import Sequence

import numpy as np

from pandemic_simulation import demographics as demo
from pandemic_simulation.config import ContactRates, PopulationConfig
from pandemic_simulation.population import Population
from pandemic_simulation.state import EpidemicState, Status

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
    mortality: float | None = None,
    hospitalization: float | None = None,
    symptom: float | None = None,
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
        mortality_rate=rate(mortality, demo.MORTALITY_BY_DECADE),
        hospitalization_rate=rate(hospitalization, demo.HOSPITALIZATION_BY_DECADE),
        symptom_rate=rate(symptom, demo.SYMPTOM_BY_DECADE),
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
    hospital_in: int = 50,
    outcome_in: int = 60,
    outcome_duration: int = 20,
    immunity: int = 500,
) -> EpidemicState:
    """A state where infected individuals are past incubation (if ``contagious``)
    and no other clock is about to ring unless asked."""
    n = population.n_individuals
    status = np.asarray(statuses, dtype=np.int8)
    assert status.size == n, f"expected {n} statuses, got {status.size}"
    durations = (
        np.full(n, 5, dtype=np.int64),
        np.full(n, hospital_in, dtype=np.int64),
        np.full(n, outcome_duration, dtype=np.int64),
        np.full(n, immunity, dtype=np.int64),
    )
    return EpidemicState(
        status=status.copy(),
        days_to_contagious=np.full(n, -1 if contagious else 3, dtype=np.int64),
        days_to_hospital=np.full(n, hospital_in, dtype=np.int64),
        days_to_outcome=np.full(n, outcome_in, dtype=np.int64),
        days_of_immunity=np.full(n, immunity, dtype=np.int64),
        durations=durations,
        behavior=population.behavior.copy(),
    )


H, I, M, D, P, S = (Status.HEALTHY, Status.INFECTED, Status.IMMUNE, Status.DEAD, Status.HOSPITALIZED, Status.ISOLATED)
