"""Agent-based simulation of an epidemic in a synthetic town.

Typical use::

    from pandemic_simulation import get_scenario, run_scenario

    scenario = get_scenario(0)
    config = scenario.configure({"population.n_individuals": 5000, "n_days": 120})
    result = run_scenario(scenario, config, {}, n_runs=10, seed=1)
    result.mean("dead")
"""

from pandemic_simulation.config import (
    Bounds,
    ConfigError,
    ContactRates,
    DiseaseConfig,
    PopulationConfig,
    SimulationConfig,
    with_overrides,
)
from pandemic_simulation.engine import DayContext, Policy, simulate
from pandemic_simulation.population import Population, build_population
from pandemic_simulation.results import EnsembleResult, RunResult, SweepResult
from pandemic_simulation.runner import population_for, run_scenario
from pandemic_simulation.scenarios import SCENARIOS, Scenario, get_scenario
from pandemic_simulation.state import EpidemicState, Status

__version__ = "1.0.0"

__all__ = [
    "SCENARIOS",
    "Bounds",
    "ConfigError",
    "ContactRates",
    "DayContext",
    "DiseaseConfig",
    "EnsembleResult",
    "EpidemicState",
    "Policy",
    "Population",
    "PopulationConfig",
    "RunResult",
    "Scenario",
    "SimulationConfig",
    "Status",
    "SweepResult",
    "__version__",
    "build_population",
    "get_scenario",
    "population_for",
    "run_scenario",
    "simulate",
    "with_overrides",
]
