"""Small vectorised building blocks shared by the population builder and the dynamics."""

from __future__ import annotations

import numpy as np
import numpy.typing as npt

IntArray = npt.NDArray[np.int64]
FloatArray = npt.NDArray[np.float64]
BoolArray = npt.NDArray[np.bool_]


def expand_ranges(starts: IntArray, lengths: IntArray) -> tuple[IntArray, IntArray]:
    """Concatenate ``range(start, start + length)`` for every pair, without a Python loop.

    Returns the concatenated positions and, for each of them, the index of the
    range it came from.

    >>> expand_ranges(np.array([10, 20]), np.array([2, 3]))
    (array([10, 11, 20, 21, 22]), array([0, 0, 1, 1, 1]))
    """
    lengths = np.asarray(lengths, dtype=np.int64)
    owner = np.repeat(np.arange(lengths.size, dtype=np.int64), lengths)
    first = np.cumsum(lengths) - lengths
    offsets = np.arange(owner.size, dtype=np.int64) - np.repeat(first, lengths)
    return np.repeat(np.asarray(starts, dtype=np.int64), lengths) + offsets, owner


def csr_from_groups(groups: IntArray, n_groups: int) -> tuple[IntArray, IntArray]:
    """Index items by group, compressed-sparse-row style.

    Returns ``(indptr, items)`` such that the items of group ``g`` are
    ``items[indptr[g]:indptr[g + 1]]``, in their original relative order.
    """
    groups = np.asarray(groups, dtype=np.int64)
    items = np.argsort(groups, kind="stable").astype(np.int64)
    counts = np.bincount(groups, minlength=n_groups)
    indptr = np.zeros(n_groups + 1, dtype=np.int64)
    np.cumsum(counts, out=indptr[1:])
    return indptr, items


def rank_within_groups(groups: IntArray, keys: FloatArray) -> IntArray:
    """Position of each item within its group once the group is sorted by ``keys``.

    With uniform random keys, keeping the items of rank ``< k`` draws ``k``
    items per group without replacement.
    """
    order = np.lexsort((keys, groups))
    sorted_groups = groups[order]
    starts = np.flatnonzero(np.r_[True, sorted_groups[1:] != sorted_groups[:-1]])
    lengths = np.diff(np.r_[starts, sorted_groups.size])
    ranks_sorted = np.arange(sorted_groups.size, dtype=np.int64) - np.repeat(starts, lengths)
    ranks = np.empty_like(ranks_sorted)
    ranks[order] = ranks_sorted
    return ranks


def sample_within_groups(groups: IntArray, cap: int, rng: np.random.Generator) -> BoolArray:
    """Mask selecting at most ``cap`` items of each group, uniformly without replacement."""
    if groups.size == 0:
        return np.zeros(0, dtype=bool)
    return rank_within_groups(groups, rng.random(groups.size)) < cap


def unique_pairs(left: IntArray, right: IntArray) -> tuple[IntArray, IntArray]:
    """Drop duplicate ``(left, right)`` pairs; the result is sorted by ``left`` then ``right``."""
    if left.size == 0:
        return left, right
    order = np.lexsort((right, left))
    left, right = left[order], right[order]
    keep = np.r_[True, (left[1:] != left[:-1]) | (right[1:] != right[:-1])]
    return left[keep], right[keep]
