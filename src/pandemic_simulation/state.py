"""Mutable per-run epidemic state."""

from __future__ import annotations

from dataclasses import dataclass
from enum import IntEnum

import numpy as np
import numpy.typing as npt

from pandemic_simulation._arrays import BoolArray, FloatArray, IntArray
from pandemic_simulation.config import Bounds, DiseaseConfig
from pandemic_simulation.population import Population


class Status(IntEnum):
    """Health status of an individual.

    ::

        HEALTHY -> INFECTED -> (HOSPITALIZED | ISOLATED) -> DEAD
                                                         -> IMMUNE -> HEALTHY (waning)

    Only ``INFECTED`` individuals past their incubation spread the virus:
    isolated and hospitalised patients are assumed not to infect anyone.
    """

    HEALTHY = 0
    INFECTED = 1
    IMMUNE = 2
    DEAD = 3
    HOSPITALIZED = 4
    ISOLATED = 5


#: Statuses in which an individual carries the virus and the disease clock runs.
CARRIER_STATUSES = (Status.INFECTED, Status.ISOLATED, Status.HOSPITALIZED)


def _draw_days(rng: np.random.Generator, bounds: Bounds, n: int) -> IntArray:
    return np.floor(bounds.low + (bounds.high - bounds.low) * rng.random(n)).astype(np.int64)


@dataclass(eq=False)
class EpidemicState:
    """Status and disease clocks of every individual during one run.

    Clocks count down while an individual carries the virus. Each individual
    keeps their own durations for life: after immunity wanes, a reinfection
    replays the same timeline.
    """

    status: npt.NDArray[np.int8]
    days_to_contagious: IntArray
    days_to_hospital: IntArray
    days_to_outcome: IntArray
    days_of_immunity: IntArray
    durations: tuple[IntArray, IntArray, IntArray, IntArray]
    #: Run-local copy of the population's behaviour: scenarios may alter it.
    behavior: FloatArray
    #: Infections since the last call to :meth:`take_new_cases`.
    new_cases: int = 0

    @classmethod
    def initial(
        cls,
        population: Population,
        disease: DiseaseConfig,
        initial_infections: float,
        rng: np.random.Generator,
    ) -> EpidemicState:
        n = population.n_individuals
        status = np.full(n, Status.HEALTHY, dtype=np.int8)
        status[rng.random(n) < initial_infections / n] = Status.INFECTED
        durations = (
            _draw_days(rng, disease.contagion_days, n),
            _draw_days(rng, disease.hospitalization_days, n),
            _draw_days(rng, disease.outcome_days, n),
            _draw_days(rng, disease.immunity_days, n),
        )
        return cls(
            status=status,
            days_to_contagious=durations[0].copy(),
            days_to_hospital=durations[1].copy(),
            days_to_outcome=durations[2].copy(),
            days_of_immunity=durations[3].copy(),
            durations=durations,
            behavior=population.behavior.copy(),
        )

    @property
    def n_individuals(self) -> int:
        return int(self.status.size)

    def has(self, *statuses: Status) -> BoolArray:
        result: BoolArray = np.isin(self.status, statuses)
        return result

    def contagious(self) -> BoolArray:
        result: BoolArray = (self.status == Status.INFECTED) & (self.days_to_contagious <= 0)
        return result

    def count(self, status: Status) -> int:
        return int(np.count_nonzero(self.status == status))

    def infect(self, individuals: IntArray) -> int:
        """Infect those of ``individuals`` who are healthy; return how many were."""
        individuals = np.unique(individuals)
        individuals = individuals[self.status[individuals] == Status.HEALTHY]
        self.status[individuals] = Status.INFECTED
        self.new_cases += int(individuals.size)
        return int(individuals.size)

    def reset_clocks(self, individuals: IntArray) -> None:
        """Restore the disease clocks of ``individuals`` to their initial durations."""
        self.days_to_contagious[individuals] = self.durations[0][individuals]
        self.days_to_hospital[individuals] = self.durations[1][individuals]
        self.days_to_outcome[individuals] = self.durations[2][individuals]
        self.days_of_immunity[individuals] = self.durations[3][individuals]

    def take_new_cases(self) -> int:
        cases, self.new_cases = self.new_cases, 0
        return cases
