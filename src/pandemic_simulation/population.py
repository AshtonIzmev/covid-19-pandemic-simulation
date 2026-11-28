"""The synthetic town: who lives where, works where, shops where and commutes with whom.

A :class:`Population` is immutable once built and holds only numpy arrays, so
it can be shared by every run of an ensemble, shipped to worker processes
cheaply, and saved with :func:`numpy.savez`.

Layout
------
Individuals are numbered ``0..n-1`` and grouped by household: the members of
house ``h`` are ``range(house_indptr[h], house_indptr[h + 1])``. Relations to
other places use compressed sparse rows (``*_indptr`` / ``*_members``).
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from pandemic_simulation import demographics as demo
from pandemic_simulation._arrays import (
    BoolArray,
    FloatArray,
    IntArray,
    csr_from_groups,
    expand_ranges,
    sample_within_groups,
    unique_pairs,
)
from pandemic_simulation.config import PopulationConfig

#: Upper bound on the size of temporary matrices, in elements.
_CHUNK_ELEMENTS = 4_000_000


@dataclass(frozen=True, eq=False)
class Population:
    config: PopulationConfig

    # Households
    house_of: IntArray  #: (n,) household of each individual
    house_indptr: IntArray  #: (n_houses + 1,) members of house h are house_indptr[h]:house_indptr[h+1]
    house_positions: FloatArray  #: (n_houses, 2) in the unit square

    # Individuals
    age: IntArray
    is_adult: BoolArray  #: the first two members of every household
    behavior: FloatArray  #: lockdown compliance, > 1 is riskier
    infection_fatality: FloatArray  #: probability that an infection is fatal
    hospitalization_risk: FloatArray  #: probability that an infection needs hospital care
    symptomatic_fraction: FloatArray  #: probability that an infection is symptomatic

    # Work: every adult works
    workplace_of: IntArray  #: (n,) workplace, or -1
    workplace_indptr: IntArray
    workplace_members: IntArray
    workplace_positions: FloatArray

    # Shopping
    store_positions: FloatArray
    house_stores: IntArray  #: (n_houses, k) nearest stores, closest first

    # Commuting: people a worker may share public transport with
    transport_indptr: IntArray  #: (n + 1,)
    transport_contacts: IntArray

    @property
    def n_individuals(self) -> int:
        return int(self.house_of.size)

    @property
    def n_houses(self) -> int:
        return int(self.house_indptr.size - 1)

    @property
    def n_workplaces(self) -> int:
        return int(self.workplace_indptr.size - 1)

    @property
    def n_stores(self) -> int:
        return int(self.store_positions.shape[0])

    @property
    def is_worker(self) -> BoolArray:
        result: BoolArray = self.workplace_of >= 0
        return result

    def house_members(self, house: int) -> IntArray:
        return np.arange(self.house_indptr[house], self.house_indptr[house + 1])

    def coworkers(self, workplace: int) -> IntArray:
        return self.workplace_members[self.workplace_indptr[workplace] : self.workplace_indptr[workplace + 1]]

    def transport_contacts_of(self, individual: int) -> IntArray:
        return self.transport_contacts[self.transport_indptr[individual] : self.transport_indptr[individual + 1]]


def build_population(config: PopulationConfig, rng: np.random.Generator) -> Population:
    """Generate a town from its structural parameters. Deterministic for a given ``rng`` state."""
    n = config.n_individuals

    sizes = demo.household_sizes(rng, n)
    n_houses = sizes.size
    house_indptr = np.zeros(n_houses + 1, dtype=np.int64)
    np.cumsum(sizes, out=house_indptr[1:])
    house_of = np.repeat(np.arange(n_houses, dtype=np.int64), sizes)
    rank_in_house = np.arange(n, dtype=np.int64) - house_indptr[house_of]
    # Children cannot live alone: the first two members of a household are adults.
    is_adult = rank_in_house < 2

    age = np.empty(n, dtype=np.int64)
    age[is_adult] = demo.sample_ages(rng, int(is_adult.sum()), adult=True)
    age[~is_adult] = demo.sample_ages(rng, int((~is_adult).sum()), adult=False)

    workplace_of = _assign_workplaces(rng, is_adult)
    n_workplaces = int(np.max(workplace_of)) + 1
    workplace_indptr, members_sorted = csr_from_groups(workplace_of[workplace_of >= 0], n_workplaces)
    workplace_members = np.flatnonzero(workplace_of >= 0)[members_sorted]

    house_positions = rng.random((n_houses, 2))
    workplace_positions = demo.center_weighted_uniform(rng, (n_workplaces, 2))
    store_positions = rng.random((max(1, n_houses // config.houses_per_store), 2))
    house_stores = _nearest(house_positions, store_positions, config.store_choices)

    behavior = demo.behaviors(rng, n)

    transport_indptr, transport_contacts = _transport_contacts(
        rng,
        workplace_of,
        house_block=_block(house_positions[house_of], config.grid_blocks),
        work_block=_block(workplace_positions[np.maximum(workplace_of, 0)], config.grid_blocks),
        grid=config.grid_blocks,
        cap=config.transport_contact_cap,
    )

    return Population(
        config=config,
        house_of=house_of,
        house_indptr=house_indptr,
        house_positions=house_positions,
        age=age,
        is_adult=is_adult,
        behavior=behavior,
        infection_fatality=demo.rate_by_age(demo.INFECTION_FATALITY_BY_DECADE, age),
        hospitalization_risk=demo.rate_by_age(demo.HOSPITALIZATION_BY_DECADE, age),
        symptomatic_fraction=demo.rate_by_age(demo.SYMPTOMATIC_BY_DECADE, age),
        workplace_of=workplace_of,
        workplace_indptr=workplace_indptr,
        workplace_members=workplace_members,
        workplace_positions=workplace_positions,
        store_positions=store_positions,
        house_stores=house_stores,
        transport_indptr=transport_indptr,
        transport_contacts=transport_contacts,
    )


def _assign_workplaces(rng: np.random.Generator, is_adult: BoolArray) -> IntArray:
    workers = rng.permutation(np.flatnonzero(is_adult))
    sizes = demo.company_sizes(rng, workers.size)
    workplace_of = np.full(is_adult.size, -1, dtype=np.int64)
    workplace_of[workers] = np.repeat(np.arange(sizes.size, dtype=np.int64), sizes)
    return workplace_of


def _nearest(points: FloatArray, sites: FloatArray, k: int) -> IntArray:
    """Indices of the ``k`` sites nearest to each point, closest first."""
    k = min(k, sites.shape[0])
    result = np.empty((points.shape[0], k), dtype=np.int64)
    chunk = max(1, _CHUNK_ELEMENTS // sites.shape[0])
    for start in range(0, points.shape[0], chunk):
        block = points[start : start + chunk]
        dist = ((block[:, None, :] - sites[None, :, :]) ** 2).sum(axis=2)
        nearest = (
            np.argpartition(dist, k - 1, axis=1)[:, :k]
            if k < sites.shape[0]
            else np.tile(np.arange(k), (block.shape[0], 1))
        )
        order = np.argsort(np.take_along_axis(dist, nearest, axis=1), axis=1)
        result[start : start + chunk] = np.take_along_axis(nearest, order, axis=1)
    return result


def _block(positions: FloatArray, grid: int) -> IntArray:
    return np.minimum((positions * grid).astype(np.int64), grid - 1)


def _transport_contacts(
    rng: np.random.Generator,
    workplace_of: IntArray,
    house_block: IntArray,
    work_block: IntArray,
    grid: int,
    cap: int,
) -> tuple[IntArray, IntArray]:
    """Who each worker may meet while commuting.

    A commute follows a Manhattan walk across the grid from the home block to
    the work block (first along y, then along x). Two workers can meet in any
    block both walks cross. To keep the contact graph sparse, each worker mixes
    in at most ``cap`` blocks of their walk and meets at most ``cap`` people in
    each of them.
    """
    n = workplace_of.size
    workers = np.flatnonzero(workplace_of >= 0)
    hx, hy = house_block[workers, 0], house_block[workers, 1]
    wx, wy = work_block[workers, 0], work_block[workers, 1]
    dy, dx = np.abs(wy - hy), np.abs(wx - hx)

    step, owner = expand_ranges(np.zeros(workers.size, dtype=np.int64), dx + dy + 1)
    on_first_leg = step <= dy[owner]
    x = np.where(on_first_leg, hx[owner], hx[owner] + np.sign(wx - hx)[owner] * (step - dy[owner]))
    y = np.where(on_first_leg, hy[owner] + np.sign(wy - hy)[owner] * step, wy[owner])
    walk_worker, walk_block = workers[owner], x * grid + y

    block_indptr, order = csr_from_groups(walk_block, grid * grid)
    block_members = walk_worker[order]

    chosen = sample_within_groups(walk_worker, cap, rng)
    chooser, chosen_block = walk_worker[chosen], walk_block[chosen]

    sources: list[IntArray] = []
    targets: list[IntArray] = []
    by_block_indptr, by_block = csr_from_groups(chosen_block, grid * grid)
    for block in np.flatnonzero(np.diff(by_block_indptr)).tolist():
        riders = chooser[by_block[by_block_indptr[block] : by_block_indptr[block + 1]]]
        members = block_members[block_indptr[block] : block_indptr[block + 1]]
        if members.size <= cap:
            sources.append(np.repeat(riders, members.size))
            targets.append(np.tile(members, riders.size))
            continue
        rows = max(1, _CHUNK_ELEMENTS // members.size)
        for start in range(0, riders.size, rows):
            part = riders[start : start + rows]
            picks = np.argpartition(rng.random((part.size, members.size)), cap - 1, axis=1)[:, :cap]
            sources.append(np.repeat(part, cap))
            targets.append(members[picks].ravel())

    src = np.concatenate(sources) if sources else np.zeros(0, dtype=np.int64)
    dst = np.concatenate(targets) if targets else np.zeros(0, dtype=np.int64)
    not_self = src != dst
    src, dst = unique_pairs(src[not_self], dst[not_self])
    indptr = np.zeros(n + 1, dtype=np.int64)
    np.cumsum(np.bincount(src, minlength=n), out=indptr[1:])
    return indptr, dst
