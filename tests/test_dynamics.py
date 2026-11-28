"""Each transmission and progression rule, on towns small enough to know the answer."""

import dataclasses

import numpy as np
import pytest

from pandemic_simulation import dynamics
from pandemic_simulation.config import DiseaseConfig
from pandemic_simulation.state import Status

from helpers import NO_CONTACT, D, H, I, M, P, S, make_population, make_state

CERTAIN_HOUSE = dataclasses.replace(NO_CONTACT, house=1.0)
DISEASE = DiseaseConfig()


class TestExposures:
    def test_certain_exposure_infects_and_counts_a_new_case(self, rng):
        pop = make_population([3])
        state = make_state(pop, [H, H, H])
        assert dynamics.apply_exposures(state, np.array([0, 2]), np.array([1.0, 1.0]), rng) == 2
        assert state.status.tolist() == [I, H, I]
        assert state.new_cases == 2

    def test_only_healthy_individuals_can_be_infected(self, rng):
        pop = make_population([5])
        state = make_state(pop, [M, D, P, S, I])
        assert dynamics.apply_exposures(state, np.arange(5), np.ones(5), rng) == 0
        assert state.status.tolist() == [M, D, P, S, I]

    def test_repeated_exposures_of_one_person_count_once(self, rng):
        pop = make_population([2])
        state = make_state(pop, [H, H])
        assert dynamics.apply_exposures(state, np.array([1, 1, 1]), np.array([1.0, 0.5, 0.2]), rng) == 1


class TestHouses:
    def test_contagious_member_infects_the_household_only(self, rng):
        pop = make_population([3, 2])
        state = make_state(pop, [I, H, H, H, H])
        dynamics.propagate_in_houses(pop, state, CERTAIN_HOUSE, rng)
        assert state.status.tolist() == [I, I, I, H, H]

    def test_incubating_carriers_are_not_contagious_yet(self, rng):
        pop = make_population([3])
        state = make_state(pop, [I, H, H], contagious=False)
        assert dynamics.propagate_in_houses(pop, state, CERTAIN_HOUSE, rng) == 0

    @pytest.mark.parametrize("carrier", [S, P, D, M])
    def test_isolated_hospitalised_dead_and_immune_do_not_spread(self, rng, carrier):
        pop = make_population([2])
        state = make_state(pop, [carrier, H])
        assert dynamics.propagate_in_houses(pop, state, CERTAIN_HOUSE, rng) == 0

    def test_careful_behaviour_reduces_household_transmission(self, rng):
        pop = make_population([2] * 4000, behavior=0.5)
        state = make_state(pop, [I, H] * 4000)
        rates = dataclasses.replace(NO_CONTACT, house=0.8)
        infected = dynamics.propagate_in_houses(pop, state, rates, rng)
        assert infected / 4000 == pytest.approx(0.4, abs=0.03)


class TestCommuting:
    def test_nobody_leaves_home_under_full_remote_work(self, rng):
        pop = make_population([2, 2], workplace_of=[0, 0, 0, 0])
        state = make_state(pop, [H] * 4)
        rates = dataclasses.replace(NO_CONTACT, remote_work=1.0)
        assert not dynamics.draw_commuters(pop, state, rates, rng).any()

    def test_only_able_workers_commute(self, rng):
        pop = make_population([3, 3], workplace_of=[0, 0, -1, 0, 0, -1], behavior=1.5)
        state = make_state(pop, [H, S, H, P, D, H])
        commuting = dynamics.draw_commuters(pop, state, NO_CONTACT, rng)
        assert commuting.tolist() == [True, False, False, False, False, False]


class TestTransport:
    def test_contagious_commuter_infects_fellow_commuters(self, rng):
        pop = make_population([1, 1, 1, 1], workplace_of=[0, 1, 2, 3], transport={0: [1, 2, 3]})
        state = make_state(pop, [I, H, H, H])
        rates = dataclasses.replace(NO_CONTACT, transport=1.0)
        commuting = np.array([True, True, False, True])
        dynamics.propagate_in_transport(pop, state, rates, commuting, rng)
        # 2 worked from home that day, so they could not be met on the bus.
        assert state.status.tolist() == [I, I, H, I]

    def test_a_commuter_meets_at_most_the_contact_cap(self, rng):
        contacts = list(range(1, 21))
        pop = make_population([1] * 21, workplace_of=list(range(21)), transport={0: contacts}, transport_contact_cap=5)
        state = make_state(pop, [I] + [H] * 20)
        rates = dataclasses.replace(NO_CONTACT, transport=1.0)
        assert dynamics.propagate_in_transport(pop, state, rates, np.ones(21, dtype=bool), rng) == 5

    def test_the_cap_applies_to_fellow_commuters_actually_on_board(self, rng):
        # Regression: the cap used to be applied before dropping contacts who stayed home,
        # which divided transmission by about ten under lockdown.
        pop = make_population(
            [1] * 21, workplace_of=list(range(21)), transport={0: list(range(1, 21))}, transport_contact_cap=5
        )
        state = make_state(pop, [I] + [H] * 20)
        commuting = np.zeros(21, dtype=bool)
        commuting[[0, 16, 17, 18, 19, 20]] = True
        rates = dataclasses.replace(NO_CONTACT, transport=1.0)
        assert dynamics.propagate_in_transport(pop, state, rates, commuting, rng) == 5
        assert (state.status[16:] == Status.INFECTED).all()

    def test_infectors_who_stay_home_infect_nobody_on_the_bus(self, rng):
        pop = make_population([1, 1], workplace_of=[0, 1], transport={0: [1]})
        state = make_state(pop, [I, H])
        rates = dataclasses.replace(NO_CONTACT, transport=1.0)
        assert dynamics.propagate_in_transport(pop, state, rates, np.array([False, True]), rng) == 0


class TestWorkplaces:
    def test_infects_present_coworkers_only(self, rng):
        pop = make_population([1] * 5, workplace_of=[0, 0, 0, 1, 1])
        state = make_state(pop, [I, H, H, H, H])
        rates = dataclasses.replace(NO_CONTACT, work=1.0)
        commuting = np.array([True, True, False, True, True])
        dynamics.propagate_in_workplaces(pop, state, rates, commuting, rng)
        assert state.status.tolist() == [I, I, H, H, H]

    def test_both_behaviours_scale_the_risk(self, rng):
        n_pairs = 4000
        pop = make_population([1] * (2 * n_pairs), workplace_of=np.repeat(np.arange(n_pairs), 2), behavior=0.8)
        state = make_state(pop, [I, H] * n_pairs)
        rates = dataclasses.replace(NO_CONTACT, work=0.5)
        infected = dynamics.propagate_in_workplaces(pop, state, rates, np.ones(2 * n_pairs, dtype=bool), rng)
        assert infected / n_pairs == pytest.approx(0.5 * 0.8 * 0.8, abs=0.03)


class TestStores:
    def test_exactly_one_able_adult_per_household_shops(self, rng):
        pop = make_population([4, 3, 2, 1])
        state = make_state(pop, [H, H, H, H, S, P, H, D, I, H])
        shoppers, _ = dynamics.draw_shoppers(pop, state, NO_CONTACT, rng)
        houses = pop.house_of[shoppers]
        assert sorted(houses.tolist()) == [0, 2, 3]  # house 1 has no able adult
        assert pop.is_adult[shoppers].all()
        assert shoppers[houses == 2].tolist() == [8]  # 7 is dead

    def test_store_choice_follows_the_preference(self, rng):
        n = 20_000
        pop = make_population([1] * n, house_stores=[[0, 1, 2]] * n)
        state = make_state(pop, [H] * n)
        rates = dataclasses.replace(NO_CONTACT, store_preference=0.5)
        _, stores = dynamics.draw_shoppers(pop, state, rates, rng)
        # nearest with p, next with p(1-p), the last candidate takes the rest
        np.testing.assert_allclose(np.bincount(stores, minlength=3) / n, [0.5, 0.25, 0.25], atol=0.015)

    def test_no_preference_sends_everyone_to_the_farthest_candidate(self, rng):
        pop = make_population([1, 1], house_stores=[[0, 1], [1, 0]])
        state = make_state(pop, [H, H])
        _, stores = dynamics.draw_shoppers(pop, state, dataclasses.replace(NO_CONTACT, store_preference=0.0), rng)
        assert stores.tolist() == [1, 0]

    def test_shoppers_at_the_same_store_infect_each_other(self, rng):
        pop = make_population([1, 1, 1], house_stores=[[0], [0], [1]])
        state = make_state(pop, [I, H, H])
        assert dynamics.propagate_in_stores(pop, state, dataclasses.replace(NO_CONTACT, store=1.0), rng) == 1
        assert state.status.tolist() == [I, I, H]


class TestProgression:
    def test_only_carriers_clocks_run(self, rng):
        pop = make_population([4])
        state = make_state(pop, [H, I, S, P])
        dynamics.progress_disease(pop, state, DISEASE, available_beds=10, rng=rng)
        assert state.days_to_outcome.tolist() == [60, 59, 59, 59]
        assert state.days_to_contagious.tolist() == [-1, -2, -2, -2]

    def test_hospitalisation_isolates_infected_relatives(self, rng):
        pop = make_population([4, 1], hospitalization=1.0, symptom=0.0)
        state = make_state(pop, [I, I, H, M, I], hospital_in=1)
        state.days_to_hospital[1] = 5
        dynamics.progress_disease(pop, state, DISEASE, available_beds=10, rng=rng)
        assert state.status.tolist() == [P, S, H, M, P]

    def test_hospitalisation_only_happens_on_the_day_it_falls_due(self, rng):
        pop = make_population([1], hospitalization=1.0, symptom=0.0)
        state = make_state(pop, [I], hospital_in=0)
        dynamics.progress_disease(pop, state, DISEASE, available_beds=10, rng=rng)
        assert state.status.tolist() == [I]

    def test_symptomatic_carriers_self_isolate(self, rng):
        pop = make_population([1, 1], hospitalization=0.0, symptom=1.0)
        state = make_state(pop, [I, I], outcome_duration=1)
        dynamics.progress_disease(pop, state, DISEASE, available_beds=10, rng=rng)
        assert state.status.tolist() == [S, S]

    @pytest.mark.parametrize(("mortality", "outcome"), [(1.0, D), (0.0, M)])
    def test_outcome_is_decided_when_its_day_comes(self, rng, mortality, outcome):
        pop = make_population([3], mortality=mortality, hospitalization=0.0, symptom=0.0)
        state = make_state(pop, [I, S, P], outcome_in=1)
        dynamics.progress_disease(pop, state, DISEASE, available_beds=10, rng=rng)
        assert state.status.tolist() == [outcome] * 3

    def test_saturated_intensive_care_raises_hospital_deaths(self, rng):
        n = 400
        pop = make_population([1] * n, mortality=0.1, hospitalization=0.0, symptom=0.0)
        state = make_state(pop, [P] * n, outcome_in=1)
        # 400 patients for 40 beds: a 10% fatality becomes certain death.
        dynamics.progress_disease(pop, state, DISEASE, available_beds=40, rng=rng)
        assert (state.status == Status.DEAD).all()

    def test_multipliers_scale_mortality(self, rng):
        pop = make_population([1] * 4000, mortality=0.1, hospitalization=0.0, symptom=0.0)
        state = make_state(pop, [I] * 4000, outcome_in=1)
        disease = dataclasses.replace(DISEASE, mortality_multiplier=5.0)
        dynamics.progress_disease(pop, state, disease, available_beds=1e9, rng=rng)
        assert np.mean(state.status == Status.DEAD) == pytest.approx(0.5, abs=0.03)

    def test_incubation_counts_from_the_day_of_infection(self, rng):
        pop = make_population([1])
        state = make_state(pop, [I])
        state.days_to_contagious[:] = 2
        contagious = []
        for _ in range(3):
            contagious.append(bool(state.contagious()[0]))
            dynamics.progress_disease(pop, state, DISEASE, available_beds=10, rng=rng)
        assert contagious == [False, False, True]

    def test_recovery_grants_the_full_immunity_duration(self, rng):
        # Regression: recoveries were decremented the day they happened, so one day of
        # immunity meant none at all.
        pop = make_population([1], mortality=0.0, hospitalization=0.0, symptom=0.0)
        state = make_state(pop, [I], outcome_in=1, immunity=1)
        dynamics.progress_disease(pop, state, DISEASE, available_beds=10, rng=rng)
        assert state.status.tolist() == [M]
        dynamics.progress_disease(pop, state, DISEASE, available_beds=10, rng=rng)
        assert state.status.tolist() == [H]

    def test_waning_immunity_restores_susceptibility_and_the_disease_clocks(self, rng):
        pop = make_population([2])
        state = make_state(pop, [M, M], immunity=1)
        state.days_of_immunity[1] = 3
        state.days_to_outcome[:] = -7
        dynamics.progress_disease(pop, state, DISEASE, available_beds=10, rng=rng)
        assert state.status.tolist() == [H, M]
        assert state.days_to_outcome[0] == state.durations[2][0]
        assert state.days_of_immunity.tolist() == [1, 2]
