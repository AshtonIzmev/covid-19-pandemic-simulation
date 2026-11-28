"""Demographic and clinical reference data, and the samplers built on them.

All samplers are vectorised and take an explicit :class:`numpy.random.Generator`,
so the population is fully determined by its seed.
"""

from __future__ import annotations

import numpy as np

from pandemic_simulation._arrays import FloatArray, IntArray

# Age-specific clinical ratios, indexed by decade of age (index 8 covers 80 and
# over). Point estimates transcribed from the publications; see docs/MODEL.md.

#: Infection fatality ratio: Verity et al. (2020), Lancet Infect Dis 20(6):669-677, Table 1.
INFECTION_FATALITY_BY_DECADE = np.array([0.00161, 0.00695, 0.0309, 0.0844, 0.161, 0.595, 1.93, 4.28, 7.80]) / 100

#: Share of infections that are hospitalised: Verity et al. (2020), Table 1.
HOSPITALIZATION_BY_DECADE = np.array([0.0, 0.0408, 1.04, 3.43, 4.25, 8.16, 11.8, 16.6, 18.4]) / 100

#: Share of infections that are symptomatic (clinical fraction): Davies et al. (2020),
#: Nat Med 26:1205-1211, posterior means by decade (70+ applied to 80+).
SYMPTOMATIC_BY_DECADE = np.array([0.29, 0.21, 0.27, 0.33, 0.40, 0.49, 0.63, 0.69, 0.69])

#: Moroccan age pyramid as (lowest age, highest age, population).
#: https://www.populationpyramid.net/morocco/2019/
AGE_PYRAMID = np.array(
    [
        (0, 4, 1729382 + 1641034),
        (5, 9, 1734443 + 1645641),
        (10, 14, 1584070 + 1501684),
        (15, 19, 1510189 + 1443267),
        (20, 24, 1483129 + 1425881),
        (25, 29, 1521166 + 1493605),
        (30, 34, 1403124 + 1443264),
        (35, 39, 1288740 + 1400801),
        (40, 44, 1078173 + 1218939),
        (45, 49, 959441 + 1095698),
        (50, 54, 916086 + 992271),
        (55, 59, 891855 + 898582),
        (60, 64, 747289 + 761406),
        (65, 69, 539573 + 541379),
        (70, 74, 317680 + 324030),
        (75, 79, 223864 + 281597),
        (80, 84, 119508 + 179777),
        (85, 89, 37110 + 72359),
        (90, 94, 7544 + 15754),
        (95, 99, 686 + 1691),
        (100, 125, 11 + 43),
    ],
    dtype=np.int64,
)

#: Children living with their parents are drawn from the age bands 0-34,
#: the first two members of a household from 20 and over.
CHILD_AGE_BANDS = slice(0, 7)
ADULT_AGE_BANDS = slice(4, None)

#: Moroccan household size: clipped normal, mean 4.52, variance 4.71.
HOUSEHOLD_SIZE_MEAN = 4.52
HOUSEHOLD_SIZE_STD = float(np.sqrt(4.71))
HOUSEHOLD_SIZE_RANGE = (1, 10)

#: Company size classes (micro, small/medium, large): share of companies and
#: ``[min, max)`` headcount.
COMPANY_CLASSES = ((0.44, 1, 3), (0.42, 3, 15), (0.14, 15, 50))

#: Compliance with lockdown rules: 1 is average, above 1 is riskier behaviour.
BEHAVIOR_MEAN, BEHAVIOR_STD, BEHAVIOR_RANGE = 1.0, 0.25, (0.5, 1.5)


def truncated_normal(
    rng: np.random.Generator, size: int, mean: float, std: float, low: float, high: float
) -> FloatArray:
    """Normal draws restricted to ``[low, high]`` by rejection."""
    out = np.empty(size, dtype=np.float64)
    filled = 0
    while filled < size:
        draws = rng.normal(mean, std, size=max(2 * (size - filled), 16))
        draws = draws[(draws >= low) & (draws <= high)][: size - filled]
        out[filled : filled + draws.size] = draws
        filled += draws.size
    return out


def household_sizes(rng: np.random.Generator, n_individuals: int) -> IntArray:
    """Sizes of consecutive households that add up to exactly ``n_individuals``."""
    low, high = HOUSEHOLD_SIZE_RANGE
    # Every household has at least one member, so n draws always cover n people.
    sizes = np.floor(truncated_normal(rng, n_individuals, HOUSEHOLD_SIZE_MEAN, HOUSEHOLD_SIZE_STD, low, high)).astype(
        np.int64
    )
    total = np.cumsum(sizes)
    n_houses = int(np.searchsorted(total, n_individuals)) + 1
    sizes = sizes[:n_houses]
    sizes[-1] -= int(total[n_houses - 1]) - n_individuals
    return sizes


def sample_ages(rng: np.random.Generator, n: int, *, adult: bool) -> IntArray:
    """Ages drawn from the pyramid, uniform within each five-year band."""
    bands = AGE_PYRAMID[ADULT_AGE_BANDS if adult else CHILD_AGE_BANDS]
    weights = bands[:, 2] / bands[:, 2].sum()
    chosen = rng.choice(len(bands), size=n, p=weights)
    ages: IntArray = rng.integers(bands[chosen, 0], bands[chosen, 1] + 1)
    return ages


def company_sizes(rng: np.random.Generator, n_workers: int) -> IntArray:
    """Headcounts of consecutive companies that employ exactly ``n_workers``."""
    shares = np.array([c[0] for c in COMPANY_CLASSES])
    lows = np.array([c[1] for c in COMPANY_CLASSES])
    highs = np.array([c[2] for c in COMPANY_CLASSES])
    # Every company has at least one employee, so n draws always cover n workers.
    kind = rng.choice(len(COMPANY_CLASSES), size=n_workers, p=shares / shares.sum())
    sizes = rng.integers(lows[kind], highs[kind])
    total = np.cumsum(sizes)
    n_companies = int(np.searchsorted(total, n_workers)) + 1
    sizes = sizes[:n_companies]
    sizes[-1] -= int(total[n_companies - 1]) - n_workers
    return sizes.astype(np.int64)


def rate_by_age(table: FloatArray, ages: IntArray) -> FloatArray:
    """Look an age-specific rate up by decade, capping at the last decade of the table."""
    return table[np.minimum(ages // 10, len(table) - 1)]


def behaviors(rng: np.random.Generator, n: int) -> FloatArray:
    low, high = BEHAVIOR_RANGE
    return truncated_normal(rng, n, BEHAVIOR_MEAN, BEHAVIOR_STD, low, high)


def center_weighted_uniform(rng: np.random.Generator, size: tuple[int, ...]) -> FloatArray:
    """Values in [0, 1] that cluster around 0.5: workplaces concentrate downtown."""
    u = rng.random(size)
    result: FloatArray = 4.0 * (u - 0.5) ** 3 + 0.5
    return result
