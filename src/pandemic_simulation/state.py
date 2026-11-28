"""Mutable per-run epidemic state, including the log of who infected whom."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import IntEnum

import numpy as np
import numpy.typing as npt

from pandemic_simulation._arrays import BoolArray, FloatArray, IntArray
from pandemic_simulation.config import Bounds, DiseaseConfig
from pandemic_simulation.population import Population


class Status(IntEnum):
    """Health status of an individual.

    ::

        HEALTHY ─▶ INFECTED ─┬─▶ ISOLATED ─────┐
                             └─▶ HOSPITALIZED ─┴─▶ DEAD | IMMUNE ─▶ HEALTHY

    ``INFECTED`` individuals spread the virus once their latent period is
    over. Isolated and hospitalised patients are assumed to infect nobody.
    """

    HEALTHY = 0
    INFECTED = 1
    IMMUNE = 2
    DEAD = 3
    HOSPITALIZED = 4
    ISOLATED = 5


#: Statuses in which an individual carries the virus.
CARRIER_STATUSES = (Status.INFECTED, Status.ISOLATED, Status.HOSPITALIZED)


class Place(IntEnum):
    """Where an infection happened."""

    SEED = 0  #: infected on day 0
    HOUSE = 1
    TRANSPORT = 2
    WORK = 3
    STORE = 4
    IMPORTED = 5  #: infected outside the town
    VOLUNTEER = 6  #: deliberately infected


def _draw_days(rng: np.random.Generator, bounds: Bounds, n: int) -> IntArray:
    return np.floor(bounds.low + (bounds.high - bounds.low) * rng.random(n)).astype(np.int64)


@dataclass(frozen=True, eq=False)
class Durations:
    """Delays drawn once per individual. A reinfection replays the same timeline."""

    latent: IntArray  #: infection -> contagious
    presymptomatic: IntArray  #: contagious -> symptom onset
    hospitalization: IntArray  #: infection -> hospital admission (severe cases)
    hospital_stay: IntArray  #: admission -> death or discharge
    recovery: IntArray  #: infection -> recovery (cases that are not hospitalised)
    immunity: IntArray  #: recovery -> susceptible again

    @classmethod
    def draw(cls, disease: DiseaseConfig, n: int, rng: np.random.Generator) -> Durations:
        return cls(
            latent=_draw_days(rng, disease.latent_days, n),
            presymptomatic=_draw_days(rng, disease.presymptomatic_days, n),
            hospitalization=_draw_days(rng, disease.hospitalization_days, n),
            hospital_stay=_draw_days(rng, disease.hospital_stay_days, n),
            recovery=_draw_days(rng, disease.recovery_days, n),
            immunity=_draw_days(rng, disease.immunity_days, n),
        )


@dataclass(eq=False)
class TransmissionLog:
    """Every infection of a run, in order: one row per infection episode."""

    day: list[IntArray] = field(default_factory=list)
    individual: list[IntArray] = field(default_factory=list)
    #: Episode (row) of the infector's own infection, or -1 for seeds and outside infections.
    source_episode: list[IntArray] = field(default_factory=list)
    place: list[IntArray] = field(default_factory=list)
    size: int = 0

    def append(self, day: int, individuals: IntArray, source_episodes: IntArray, place: Place) -> IntArray:
        """Add episodes and return their row numbers."""
        rows = np.arange(self.size, self.size + individuals.size, dtype=np.int64)
        self.day.append(np.full(individuals.size, day, dtype=np.int64))
        self.individual.append(individuals.astype(np.int64))
        self.source_episode.append(source_episodes.astype(np.int64))
        self.place.append(np.full(individuals.size, place, dtype=np.int64))
        self.size += individuals.size
        return rows

    def arrays(self) -> dict[str, IntArray]:
        def cat(parts: list[IntArray]) -> IntArray:
            return np.concatenate(parts) if parts else np.zeros(0, dtype=np.int64)

        return {
            "day": cat(self.day),
            "individual": cat(self.individual),
            "source_episode": cat(self.source_episode),
            "place": cat(self.place),
        }


@dataclass(eq=False)
class EpidemicState:
    """Status of every individual during one run.

    Severity is drawn when an individual is infected: whether the infection
    is symptomatic, and whether it is severe enough to need hospital care.
    Transitions then happen after the individual's own delays, counted from
    the day of infection.
    """

    status: npt.NDArray[np.int8]
    durations: Durations
    #: Run-local copy of the population's behaviour: scenarios may alter it.
    behavior: FloatArray
    p_symptomatic: FloatArray
    #: Probability of a severe course given a symptomatic infection.
    p_severe_if_symptomatic: FloatArray
    #: Probability of dying in hospital with intensive care available.
    p_death_in_hospital: FloatArray
    subclinical_infectiousness: float
    infected_on: IntArray
    recovered_on: IntArray
    symptomatic: BoolArray
    severe: BoolArray
    #: Episode (row of the log) of each individual's latest infection, or -1.
    episode: IntArray
    log: TransmissionLog = field(default_factory=TransmissionLog)
    #: The current day; set by the engine.
    day: int = 0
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
        p_symptomatic = np.clip(population.symptomatic_fraction, 0.0, 1.0)
        p_hospital = np.clip(population.hospitalization_risk * disease.hospitalization_multiplier, 0.0, 1.0)
        p_hospital = np.minimum(p_hospital, p_symptomatic)  # severe cases are symptomatic
        with np.errstate(divide="ignore", invalid="ignore"):
            p_severe = np.where(p_symptomatic > 0, p_hospital / p_symptomatic, 0.0)
            p_death = np.where(
                p_hospital > 0, population.infection_fatality * disease.mortality_multiplier / p_hospital, 0.0
            )
        state = cls(
            status=np.full(n, Status.HEALTHY, dtype=np.int8),
            durations=Durations.draw(disease, n, rng),
            behavior=population.behavior.copy(),
            p_symptomatic=p_symptomatic,
            p_severe_if_symptomatic=np.clip(p_severe, 0.0, 1.0),
            p_death_in_hospital=np.clip(p_death, 0.0, 1.0),
            subclinical_infectiousness=disease.subclinical_infectiousness,
            infected_on=np.full(n, -1, dtype=np.int64),
            recovered_on=np.full(n, -1, dtype=np.int64),
            symptomatic=np.zeros(n, dtype=bool),
            severe=np.zeros(n, dtype=bool),
            episode=np.full(n, -1, dtype=np.int64),
        )
        seeds = np.flatnonzero(rng.random(n) < initial_infections / n)
        state.infect(seeds, rng, Place.SEED)
        state.new_cases = 0  # seeds are the starting point, not new cases
        return state

    @property
    def n_individuals(self) -> int:
        return int(self.status.size)

    def has(self, *statuses: Status) -> BoolArray:
        result: BoolArray = np.isin(self.status, statuses)
        return result

    def contagious(self) -> BoolArray:
        """Infected individuals whose latent period is over."""
        result: BoolArray = (self.status == Status.INFECTED) & (self.day - self.infected_on >= self.durations.latent)
        return result

    def infectiousness(self, individuals: IntArray) -> FloatArray:
        """How strongly each individual transmits: behaviour, halved for subclinical cases by default."""
        factor = np.where(self.symptomatic[individuals], 1.0, self.subclinical_infectiousness)
        result: FloatArray = self.behavior[individuals] * factor
        return result

    def count(self, status: Status) -> int:
        return int(np.count_nonzero(self.status == status))

    def infect(
        self,
        individuals: IntArray,
        rng: np.random.Generator,
        place: Place,
        source_episodes: IntArray | None = None,
    ) -> int:
        """Infect those of ``individuals`` who are healthy; return how many were.

        ``source_episodes`` gives, for each individual, the log row of the
        infection that caused theirs (-1 when it came from outside).
        """
        individuals = np.asarray(individuals, dtype=np.int64)
        sources = np.full(individuals.size, -1, dtype=np.int64) if source_episodes is None else source_episodes
        individuals, first = np.unique(individuals, return_index=True)
        sources = sources[first]
        healthy = self.status[individuals] == Status.HEALTHY
        individuals, sources = individuals[healthy], sources[healthy]
        n = individuals.size
        self.status[individuals] = Status.INFECTED
        self.infected_on[individuals] = self.day
        self.symptomatic[individuals] = rng.random(n) < self.p_symptomatic[individuals]
        self.severe[individuals] = self.symptomatic[individuals] & (
            rng.random(n) < self.p_severe_if_symptomatic[individuals]
        )
        self.episode[individuals] = self.log.append(self.day, individuals, sources, place)
        self.new_cases += int(n)
        return int(n)

    def recover(self, individuals: IntArray) -> None:
        """Mark ``individuals`` immune from the next day on."""
        self.status[individuals] = Status.IMMUNE
        self.recovered_on[individuals] = self.day + 1

    def immunize(self, individuals: IntArray) -> None:
        """Make ``individuals`` immune from today (vaccination)."""
        self.status[individuals] = Status.IMMUNE
        self.recovered_on[individuals] = self.day

    def take_new_cases(self) -> int:
        cases, self.new_cases = self.new_cases, 0
        return cases
