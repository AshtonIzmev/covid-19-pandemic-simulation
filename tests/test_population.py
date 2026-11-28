import numpy as np
import pytest

from pandemic_simulation import PopulationConfig, build_population


def walk_blocks(start, end, grid):
    """Reference Manhattan walk: along y first, then along x."""
    (x, y), (tx, ty) = start, end
    blocks = [(x, y)]
    while y != ty:
        y += 1 if ty > y else -1
        blocks.append((x, y))
    while x != tx:
        x += 1 if tx > x else -1
        blocks.append((x, y))
    return {bx * grid + by for bx, by in blocks}


class TestHouseholds:
    def test_everyone_belongs_to_exactly_one_contiguous_household(self, town):
        assert town.house_indptr[0] == 0
        assert town.house_indptr[-1] == town.n_individuals
        for h in (0, 1, town.n_houses - 1):
            np.testing.assert_array_equal(town.house_of[town.house_members(h)], h)

    def test_the_first_two_members_of_each_household_are_the_adults(self, town):
        rank = np.arange(town.n_individuals) - town.house_indptr[town.house_of]
        np.testing.assert_array_equal(town.is_adult, rank < 2)

    def test_adults_and_children_come_from_their_age_bands(self, town):
        assert town.age[town.is_adult].min() >= 20
        assert town.age[~town.is_adult].max() <= 34

    def test_age_specific_rates_match_the_tables(self, town):
        from pandemic_simulation import demographics as demo

        expected = demo.rate_by_age(demo.INFECTION_FATALITY_BY_DECADE, town.age)
        np.testing.assert_array_equal(town.infection_fatality, expected)


class TestWork:
    def test_every_adult_and_only_adults_work(self, town):
        np.testing.assert_array_equal(town.is_worker, town.is_adult)

    def test_workplace_index_is_consistent(self, town):
        for w in range(town.n_workplaces):
            members = town.coworkers(w)
            np.testing.assert_array_equal(town.workplace_of[members], w)
        assert town.workplace_indptr[-1] == town.is_worker.sum()

    def test_companies_have_realistic_sizes(self, town):
        sizes = np.diff(town.workplace_indptr)
        assert sizes.min() >= 1
        assert sizes.max() < 50


class TestShopping:
    def test_households_use_their_nearest_stores_closest_first(self, town):
        dist = ((town.house_positions[:, None] - town.store_positions[None]) ** 2).sum(axis=2)
        expected = np.argsort(dist, axis=1)[:, : town.config.store_choices]
        np.testing.assert_array_equal(town.house_stores, expected)

    def test_store_count_follows_houses_per_store(self, town):
        assert town.n_stores == town.n_houses // town.config.houses_per_store


class TestTransport:
    def test_only_workers_have_commuting_contacts_and_never_themselves(self, town):
        degree = np.diff(town.transport_indptr)
        assert (degree[~town.is_worker] == 0).all()
        assert town.is_worker[town.transport_contacts].all()
        for i in np.flatnonzero(town.is_worker)[:200]:
            contacts = town.transport_contacts_of(i)
            assert i not in contacts
            assert np.unique(contacts).size == contacts.size

    def test_contacts_are_capped(self, town):
        cap = town.config.transport_contact_cap
        assert np.diff(town.transport_indptr).max() <= cap * cap

    def test_contacts_share_a_block_of_their_commute(self, town):
        grid = town.config.grid_blocks

        def walk(i):
            home = tuple(np.minimum((town.house_positions[town.house_of[i]] * grid).astype(int), grid - 1))
            work = tuple(np.minimum((town.workplace_positions[town.workplace_of[i]] * grid).astype(int), grid - 1))
            return walk_blocks(home, work, grid)

        for i in np.flatnonzero(town.is_worker)[:100]:
            mine = walk(i)
            for j in town.transport_contacts_of(i):
                assert mine & walk(j), f"{i} and {j} never cross paths"


class TestDeterminism:
    def test_same_seed_same_town(self):
        config = PopulationConfig(n_individuals=500)
        a = build_population(config, np.random.default_rng(3))
        b = build_population(config, np.random.default_rng(3))
        for name in ("house_of", "age", "behavior", "workplace_of", "house_stores", "transport_contacts"):
            np.testing.assert_array_equal(getattr(a, name), getattr(b, name))

    def test_different_seed_different_town(self):
        config = PopulationConfig(n_individuals=500)
        a = build_population(config, np.random.default_rng(3))
        b = build_population(config, np.random.default_rng(4))
        assert not np.array_equal(a.behavior, b.behavior)


@pytest.mark.parametrize(
    "config",
    [
        PopulationConfig(n_individuals=2),
        PopulationConfig(n_individuals=30, houses_per_store=1000, store_choices=5),
        PopulationConfig(n_individuals=300, grid_blocks=1, transport_contact_cap=1),
    ],
)
def test_degenerate_towns_are_still_valid(config):
    town = build_population(config, np.random.default_rng(0))
    assert town.n_individuals == config.n_individuals
    assert town.n_stores >= 1
    assert town.house_stores.shape[1] == min(config.store_choices, town.n_stores)
    assert np.diff(town.transport_indptr).max() <= config.transport_contact_cap**2
