import numpy as np
from hypothesis import given
from hypothesis import strategies as st

from pandemic_simulation._arrays import (
    csr_from_groups,
    expand_ranges,
    rank_within_groups,
    sample_within_groups,
    unique_pairs,
)

small_ints = st.integers(min_value=0, max_value=6)


@given(st.lists(st.tuples(st.integers(0, 100), small_ints), max_size=20))
def test_expand_ranges_matches_python(pairs):
    starts = np.array([p[0] for p in pairs], dtype=np.int64)
    lengths = np.array([p[1] for p in pairs], dtype=np.int64)
    positions, owner = expand_ranges(starts, lengths)
    expected = [(s + k, i) for i, (s, n) in enumerate(pairs) for k in range(n)]
    assert list(zip(positions.tolist(), owner.tolist(), strict=True)) == expected


@given(st.lists(small_ints, max_size=40))
def test_csr_lists_every_item_under_its_group_in_order(groups):
    groups_arr = np.array(groups, dtype=np.int64)
    indptr, items = csr_from_groups(groups_arr, 7)
    for g in range(7):
        assert items[indptr[g] : indptr[g + 1]].tolist() == [i for i, x in enumerate(groups) if x == g]


@given(st.lists(small_ints, min_size=1, max_size=40), st.integers(0, 2**32 - 1))
def test_ranks_are_a_permutation_within_each_group(groups, seed):
    groups_arr = np.array(groups, dtype=np.int64)
    ranks = rank_within_groups(groups_arr, np.random.default_rng(seed).random(groups_arr.size))
    for g in set(groups):
        assert sorted(ranks[groups_arr == g].tolist()) == list(range(groups.count(g)))


def test_ranks_follow_keys():
    ranks = rank_within_groups(np.array([0, 0, 0, 1]), np.array([0.9, 0.1, 0.5, 0.3]))
    assert ranks.tolist() == [2, 0, 1, 0]


@given(st.lists(small_ints, max_size=40), st.integers(1, 4))
def test_sampling_keeps_at_most_cap_per_group(groups, cap):
    groups_arr = np.array(groups, dtype=np.int64)
    mask = sample_within_groups(groups_arr, cap, np.random.default_rng(0))
    for g in set(groups):
        assert mask[groups_arr == g].sum() == min(cap, groups.count(g))


@given(st.lists(st.tuples(small_ints, small_ints), max_size=30))
def test_unique_pairs_sorts_and_deduplicates(pairs):
    left = np.array([p[0] for p in pairs], dtype=np.int64)
    right = np.array([p[1] for p in pairs], dtype=np.int64)
    a, b = unique_pairs(left, right)
    assert list(zip(a.tolist(), b.tolist(), strict=True)) == sorted(set(pairs))
