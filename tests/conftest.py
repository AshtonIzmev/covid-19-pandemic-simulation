from __future__ import annotations

import matplotlib
import numpy as np
import pytest

from pandemic_simulation import PopulationConfig, build_population
from pandemic_simulation.population import Population

matplotlib.use("Agg")


@pytest.fixture
def rng() -> np.random.Generator:
    return np.random.default_rng(12)


@pytest.fixture(scope="session")
def town() -> Population:
    """A realistic 2000-person town, built once for the whole session (it is immutable)."""
    return build_population(PopulationConfig(n_individuals=2000), np.random.default_rng(2020))


@pytest.fixture(autouse=True)
def _close_figures():
    yield
    import matplotlib.pyplot as plt

    plt.close("all")
