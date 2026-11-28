"""Each transmission and progression rule, on towns small enough to know the answer."""

import dataclasses

import numpy as np
import pytest

from pandemic_simulation import dynamics
from pandemic_simulation.config import DiseaseConfig
from pandemic_simulation.state import Place, Status

from helpers import NO_CONTACT, D, H, I, M, P, S, make_population, make_state

CERTAIN_HOUSE = dataclasses.replace(NO_CONTACT, house=1.0)
DISEASE = DiseaseConfig(isolation_compliance=0.0)


def progress(pop, state, disease=DISEASE, icu_beds=1e9, seed=0):
    dynamics.progress_disease(pop, state, disease, icu_beds, np.random.default_rng(seed))
    state.day += 1


class TestExposures:
    def test_certain_exposure_infects_and_counts_a_new_case(self, rng):
        pop = make_population([3])
        state = make_state(pop, [I, H, H])
        infected = dynamics.apply_exposures(state, np.array([0, 0]), np.array([1, 2]), np.ones(2), rng, Place.HOUSE)
        assert infected == 2
        assert state.status.tolist() == [I, I, I]
        assert state.new_cases == 2

    def test_only_healthy_individuals_can_be_infected(self, rng):
        pop = make_population([5])
        state = make_state(pop, [M, D, P, S, I])
        assert dynamics.apply_exposures(state, np.full(5, 4), np.arange(5), np.ones(5), rng, Place.HOUSE) == 0
        assert state.status.tolist() == [M, D, P, S, I]

    def test_repeated_exposures_of_one_person_count_once(self, rng):
        pop = make_population([4])
        state = make_state(pop, [I, I, I, H])
        sources, targets = np.array([0, 1, 2]), np.array([3, 3, 3])
        assert dynamics.apply_exposures(state, sources, targets, np.array([1.0, 0.5, 0.2]), rng, Place.HOUSE) == 1

    def test_infections_are_logged_with_their_source_place_and_day(self, rng):
        pop = make_population([2])
        state = make_state(pop, [H, H])
        state.infect(np.array([0]), rng, Place.SEED)
        dynamics.apply_exposures(state, np.array([0]), np.array([1]), np.ones(1), rng, Place.WORK)
        log = state.log.arrays()
        assert log["individual"].tolist() == [0, 1]
        assert log["source_episode"].tolist() == [-1, 0]
        assert log["place"].tolist() == [Place.SEED, Place.WORK]
        assert log["day"].tolist() == [10, 10]


class TestAttribution:
    def test_infections_are_attributed_in_proportion_to_each_exposures_hazard(self):
        n = 4000
        pop = make_population([3] * n)
        state = make_state(pop, [H, H, H] * n)
        rng = np.random.default_rng(4)
        first, second = 3 * np.arange(n), 3 * np.arange(n) + 1
        state.infect(np.r_[first, second], rng, Place.SEED)
        episode_of = state.episode.copy()
        sources = np.concatenate([first, second])
        targets = np.concatenate([first + 2, first + 2])
        probabilities = np.r_[np.full(n, 0.5), np.full(n, 0.2)]
        dynamics.apply_exposures(state, sources, targets, probabilities, rng, Place.HOUSE)
        log = state.log.arrays()
        caused = log["source_episode"][log["place"] == Place.HOUSE]
        # Source 0 carries log(0.5) / (log(0.5) + log(0.8)) of the hazard.
        expected = np.log(0.5) / (np.log(0.5) + np.log(0.8))
        assert np.isin(caused, episode_of[first]).mean() == pytest.approx(expected, abs=0.03)
        assert np.isin(caused, np.r_[episode_of[first], episode_of[second]]).all()


class TestHouses:
    def test_contagious_member_infects_the_household_only(self, rng):
        pop = make_population([3, 2])
        state = make_state(pop, [I, H, H, H, H])
        dynamics.propagate_in_houses(pop, state, CERTAIN_HOUSE, rng)
        assert state.status.tolist() == [I, I, I, H, H]
        assert set(state.log.arrays()["place"].tolist()) == {Place.HOUSE}

    def test_carriers_are_not_contagious_during_their_latent_period(self, rng):
        pop = make_population([3])
        state = make_state(pop, [I, H, H], infected_days_ago=2, latent=3)
        assert dynamics.propagate_in_houses(pop, state, CERTAIN_HOUSE, rng) == 0
        state.day += 1
        assert dynamics.propagate_in_houses(pop, state, CERTAIN_HOUSE, rng) == 2

    @pytest.mark.parametrize("carrier", [S, P, D, M])
    def test_isolated_hospitalised_dead_and_immune_do_not_spread(self, rng, carrier):
        pop = make_population([2])
        state = make_state(pop, [carrier, H])
        assert dynamics.propagate_in_houses(pop, state, CERTAIN_HOUSE, rng) == 0

    def test_careful_behaviour_reduces_household_transmission(self, rng):
        pop = make_population([2] * 4000, behavior=0.5)
        state = make_state(pop, [I, H] * 4000)
        infected = dynamics.propagate_in_houses(pop, state, dataclasses.replace(NO_CONTACT, house=0.8), rng)
        assert infected / 4000 == pytest.approx(0.4, abs=0.03)

    def test_asymptomatic_infectors_transmit_less(self, rng):
        pop = make_population([2] * 4000)
        state = make_state(pop, [I, H] * 4000, symptomatic=False, disease=DiseaseConfig(subclinical_infectiousness=0.5))
        infected = dynamics.propagate_in_houses(pop, state, dataclasses.replace(NO_CONTACT, house=0.8), rng)
        assert infected / 4000 == pytest.approx(0.4, abs=0.03)


class TestCommuting:
    def test_nobody_leaves_home_under_full_remote_work(self, rng):
        pop = make_population([2, 2], workplace_of=[0, 0, 0, 0])
        state = make_state(pop, [H] * 4)
        assert not dynamics.draw_commuters(pop, state, dataclasses.replace(NO_CONTACT, remote_work=1.0), rng).any()

    def test_only_able_workers_commute(self, rng):
        pop = make_population([3, 3], workplace_of=[0, 0, -1, 0, 0, -1], behavior=1.5)
        state = make_state(pop, [H, S, H, P, D, H])
        commuting = dynamics.draw_commuters(pop, state, NO_CONTACT, rng)
        assert commuting.tolist() == [True, False, False, False, False, False]


class TestTransport:
    def test_contagious_commuter_infects_fellow_commuters(self, rng):
        pop = make_population([1, 1, 1, 1], workplace_of=[0, 1, 2, 3], transport={0: [1, 2, 3]})
        state = make_state(pop, [I, H, H, H])
        commuting = np.array([True, True, False, True])
        dynamics.propagate_in_transport(pop, state, dataclasses.replace(NO_CONTACT, transport=1.0), commuting, rng)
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
        commuting = np.array([True, True, False, True, True])
        dynamics.propagate_in_workplaces(pop, state, dataclasses.replace(NO_CONTACT, work=1.0), commuting, rng)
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
        _, stores = dynamics.draw_shoppers(pop, state, dataclasses.replace(NO_CONTACT, store_preference=0.5), rng)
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


class TestSeverity:
    def test_severity_is_drawn_at_infection_from_age_specific_ratios(self, rng):
        n = 40_000
        pop = make_population([1] * n, symptomatic=0.6, hospitalization=0.15)
        state = make_state(pop, [H] * n)
        state.infect(np.arange(n), rng, Place.SEED)
        assert state.symptomatic.mean() == pytest.approx(0.6, abs=0.01)
        assert state.severe.mean() == pytest.approx(0.15, abs=0.01)
        assert not (state.severe & ~state.symptomatic).any()  # severe cases are symptomatic

    def test_in_hospital_fatality_reproduces_the_infection_fatality_ratio(self):
        pop = make_population([1], fatality=0.03, hospitalization=0.12, symptomatic=0.5)
        state = make_state(pop, [H])
        assert state.p_death_in_hospital[0] == pytest.approx(0.25)
        assert state.p_severe_if_symptomatic[0] == pytest.approx(0.24)

    def test_multipliers_scale_hospitalisation_and_fatality(self):
        pop = make_population([1], fatality=0.01, hospitalization=0.1, symptomatic=0.5)
        state = make_state(pop, [H], disease=DiseaseConfig(mortality_multiplier=3.0, hospitalization_multiplier=2.0))
        assert state.p_severe_if_symptomatic[0] == pytest.approx(0.4)
        assert state.p_death_in_hospital[0] == pytest.approx(0.15)

    def test_no_hospitalisation_means_no_death(self):
        pop = make_population([1], fatality=0.001, hospitalization=0.0)
        assert make_state(pop, [H]).p_death_in_hospital[0] == 0.0


class TestProgression:
    def test_symptomatic_cases_isolate_at_onset_with_the_compliance_probability(self):
        n = 10_000
        pop = make_population([1] * n)
        state = make_state(pop, [I] * n, infected_days_ago=4, latent=3, presymptomatic=2)
        progress(pop, state, DiseaseConfig(isolation_compliance=0.4))
        assert np.mean(state.status == Status.ISOLATED) == pytest.approx(0.4, abs=0.02)

    def test_asymptomatic_cases_never_isolate_on_their_own(self):
        pop = make_population([1] * 100)
        state = make_state(pop, [I] * 100, symptomatic=False, infected_days_ago=4)
        progress(pop, state, DiseaseConfig(isolation_compliance=1.0))
        assert (state.status == Status.INFECTED).all()

    def test_severe_cases_are_hospitalised_even_when_isolated(self):
        # Regression: self-isolated patients, the most symptomatic, could never reach hospital.
        pop = make_population([2, 1])
        state = make_state(pop, [I, I, S], severe=True, infected_days_ago=7, hospitalization=8)
        state.severe[1] = False
        progress(pop, state)
        assert state.status.tolist() == [P, S, P]  # the infected relative of 0 isolates

    def test_hospital_stay_ends_in_death_or_discharge(self):
        n = 10_000
        pop = make_population([1] * n, fatality=0.05, hospitalization=0.2, symptomatic=0.5)
        state = make_state(pop, [P] * n, severe=True, infected_days_ago=12, hospitalization=8, hospital_stay=5)
        progress(pop, state)
        assert np.mean(state.status == Status.DEAD) == pytest.approx(0.25, abs=0.015)
        assert set(np.unique(state.status).tolist()) == {Status.DEAD, Status.IMMUNE}

    def test_saturated_intensive_care_raises_hospital_deaths(self):
        n = 400
        pop = make_population([1] * n, fatality=0.02, hospitalization=0.2, symptomatic=0.5)
        state = make_state(pop, [P] * n, severe=True, infected_days_ago=12, hospitalization=8, hospital_stay=5)
        # 400 patients, 19% needing intensive care, 7.6 beds: pressure 10 turns a 10% fatality into 100%.
        progress(pop, state, icu_beds=7.6)
        assert (state.status == Status.DEAD).all()

    def test_mild_cases_recover_after_their_recovery_delay(self):
        pop = make_population([3])
        state = make_state(pop, [I, S, I], infected_days_ago=11, recovery=12)
        state.severe[2] = True
        progress(pop, state)
        assert state.status.tolist() == [M, M, I]  # severe cases only leave through hospital

    def test_recovery_grants_the_full_immunity_duration(self):
        pop = make_population([1])
        state = make_state(pop, [I], infected_days_ago=11, recovery=12, immunity=1)
        progress(pop, state)
        assert state.status.tolist() == [M]
        progress(pop, state)
        assert state.status.tolist() == [H]

    def test_waning_immunity_resets_the_infection(self):
        pop = make_population([2])
        state = make_state(pop, [M, M], immunity=3)
        state.recovered_on[0] = state.day - 2
        progress(pop, state)
        assert state.status.tolist() == [H, M]
        assert state.infected_on[0] == -1
        assert not state.symptomatic[0]

    def test_transitions_count_from_the_day_of_infection(self, rng):
        pop = make_population([1, 1], hospitalization=0.0)
        state = make_state(pop, [H, H], day=0)
        state.durations = dataclasses.replace(state.durations, latent=np.array([2, 2]), recovery=np.array([4, 4]))
        state.infect(np.array([0]), rng, Place.SEED)
        contagious, statuses = [], []
        for _ in range(5):
            contagious.append(bool(state.contagious()[0]))
            progress(pop, state)
            statuses.append(int(state.status[0]))
        assert contagious == [False, False, True, True, False]  # contagious from day 2 to day 3
        assert statuses[3] == Status.IMMUNE  # immune from day 4: a recovery delay of 4 days
