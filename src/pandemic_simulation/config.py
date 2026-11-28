"""Typed, validated configuration.

Every object here is a frozen dataclass: a configuration is a value, never a
bag of mutable state. Code that needs a variation builds a new one with
:func:`dataclasses.replace` or :func:`with_overrides`, so a scenario can never
leak a change into the next run.

Configuration is layered, lowest precedence first:

1. the library defaults below;
2. the scenario's own settings (:mod:`pandemic_simulation.scenarios`);
3. values set explicitly on the command line or by the caller.
"""

from __future__ import annotations

import dataclasses
import math
from dataclasses import dataclass, field
from typing import Any, NamedTuple


class ConfigError(ValueError):
    """Raised when a configuration value is out of its valid range."""


class Bounds(NamedTuple):
    """A ``[low, high)`` range that per-individual durations are drawn from."""

    low: float
    high: float


def _check_probability(name: str, value: float) -> None:
    if not (isinstance(value, (int, float)) and 0.0 <= value <= 1.0):
        raise ConfigError(f"{name} must be a probability in [0, 1], got {value!r}")


def _check_int(name: str, value: int, minimum: int) -> None:
    if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
        raise ConfigError(f"{name} must be an integer >= {minimum}, got {value!r}")


def _check_positive(name: str, value: float) -> None:
    if not (isinstance(value, (int, float)) and math.isfinite(value) and value > 0):
        raise ConfigError(f"{name} must be a finite number > 0, got {value!r}")


def _check_bounds(name: str, value: Bounds) -> None:
    low, high = value
    if not (math.isfinite(low) and math.isfinite(high) and 0 <= low <= high):
        raise ConfigError(f"{name} must satisfy 0 <= low <= high, got {tuple(value)!r}")


@dataclass(frozen=True, slots=True)
class PopulationConfig:
    """Structural parameters: they shape the synthetic town, not the epidemic."""

    n_individuals: int = 1000
    #: Number of houses served by one grocery store.
    houses_per_store: int = 20
    #: How many of the nearest stores a household may shop at.
    store_choices: int = 3
    #: The unit square is cut into ``grid_blocks x grid_blocks`` blocks to model commuting.
    grid_blocks: int = 20
    #: Caps both the blocks a commuter mixes in and the people met per block.
    transport_contact_cap: int = 10

    def __post_init__(self) -> None:
        _check_int("n_individuals", self.n_individuals, 2)
        _check_int("houses_per_store", self.houses_per_store, 1)
        _check_int("store_choices", self.store_choices, 1)
        _check_int("grid_blocks", self.grid_blocks, 1)
        _check_int("transport_contact_cap", self.transport_contact_cap, 1)


@dataclass(frozen=True, slots=True)
class DiseaseConfig:
    """Natural history of the disease.

    Durations are counted in days from infection and drawn once per individual,
    uniformly in ``[low, high)``.
    """

    #: Incubation: an infected individual becomes contagious once it is over.
    #: 4.5 to 5.8 days, https://doi.org/10.7326/M20-0504
    contagion_days: Bounds = Bounds(4, 6)
    #: Day an individual may be hospitalised (symptom onset, 8.2 to 15.6 days, same source).
    hospitalization_days: Bounds = Bounds(8, 16)
    #: Day the outcome (death or recovery) is decided, https://doi.org/10.1002/jmv.25689
    outcome_days: Bounds = Bounds(8, 31)
    #: How long recovery protects against reinfection.
    immunity_days: Bounds = Bounds(900, 1000)
    #: Scales the age-specific infection fatality rate (used by variant studies).
    mortality_multiplier: float = 1.0
    #: Scales the age-specific hospitalisation and symptom rates.
    hospitalization_multiplier: float = 1.0

    def __post_init__(self) -> None:
        for name in ("contagion_days", "hospitalization_days", "outcome_days", "immunity_days"):
            value = Bounds(*getattr(self, name))
            object.__setattr__(self, name, value)
            _check_bounds(name, value)
        # A clock of 0 days would have run out before it is first checked.
        for name in ("hospitalization_days", "outcome_days", "immunity_days"):
            if getattr(self, name).low < 1:
                raise ConfigError(f"{name} must last at least one day, got {tuple(getattr(self, name))!r}")
        _check_positive("mortality_multiplier", self.mortality_multiplier)
        _check_positive("hospitalization_multiplier", self.hospitalization_multiplier)


@dataclass(frozen=True, slots=True)
class ContactRates:
    """The knobs a lockdown turns. They may change from one day to the next."""

    #: Probability that a worker stays home on a working day.
    remote_work: float = 0.98
    #: Probability of shopping at the nearest store rather than a farther one.
    store_preference: float = 0.95
    #: Per-contact transmission probabilities, by place.
    house: float = 0.5
    work: float = 0.01
    store: float = 0.02
    transport: float = 0.01

    def __post_init__(self) -> None:
        for f in dataclasses.fields(self):
            _check_probability(f.name, getattr(self, f.name))

    @property
    def lockdown_strength(self) -> float:
        """A unitless score that grows as contacts are restricted.

        Kept from the original model so that published lockdown curves can be
        compared; only differences between two values are meaningful. It is
        infinite when no contact is possible at all.
        """
        openness = (
            math.log1p(self.house)
            + math.log1p(self.transport)
            + math.log1p(self.work)
            + math.log1p(self.store)
            + math.log(2.0 - self.store_preference)
            + math.log(2.0 - self.remote_work)
        )
        return math.inf if openness == 0 else 1.0 / openness

    def soften(self) -> ContactRates:
        """One step of lockdown loosening: fewer people stay home, contacts get riskier."""
        return ContactRates(
            remote_work=self.remote_work**2,
            store_preference=self.store_preference**2,
            house=math.sqrt(self.house),
            work=math.sqrt(self.work),
            store=math.sqrt(self.store),
            transport=math.sqrt(self.transport),
        )

    def tighten(self) -> ContactRates:
        """Exact inverse of :meth:`soften`."""
        return ContactRates(
            remote_work=math.sqrt(self.remote_work),
            store_preference=math.sqrt(self.store_preference),
            house=self.house**2,
            work=self.work**2,
            store=self.store**2,
            transport=self.transport**2,
        )

    @staticmethod
    def interpolate(confined: ContactRates, normal: ContactRates, progress: float) -> ContactRates:
        """Linear blend: ``progress=0`` is ``confined``, ``progress=1`` is ``normal``."""
        if not 0.0 <= progress <= 1.0:
            raise ConfigError(f"progress must be in [0, 1], got {progress!r}")
        values = {
            f.name: getattr(confined, f.name) + (getattr(normal, f.name) - getattr(confined, f.name)) * progress
            for f in dataclasses.fields(ContactRates)
        }
        return ContactRates(**values)


@dataclass(frozen=True, slots=True)
class SimulationConfig:
    """Everything one simulated run depends on, apart from its random seed."""

    population: PopulationConfig = field(default_factory=PopulationConfig)
    disease: DiseaseConfig = field(default_factory=DiseaseConfig)
    rates: ContactRates = field(default_factory=ContactRates)
    n_days: int = 180
    #: Expected number of individuals infected on day 0.
    initial_infections: float = 5.0
    #: Intensive care capacity; beyond it, hospitalised patients die more often.
    #: Moroccan figure, http://northafricapost.com/39786-covid-19-morocco-expands-hospital-capacity.html
    icu_beds_per_1k: float = 0.085

    def __post_init__(self) -> None:
        _check_int("n_days", self.n_days, 1)
        if not (0 <= self.initial_infections <= self.population.n_individuals):
            raise ConfigError(
                f"initial_infections must be in [0, n_individuals={self.population.n_individuals}], "
                f"got {self.initial_infections!r}"
            )
        _check_positive("icu_beds_per_1k", self.icu_beds_per_1k)

    @property
    def available_beds(self) -> float:
        return self.icu_beds_per_1k * self.population.n_individuals / 1000.0


def with_overrides(config: Any, overrides: dict[str, Any]) -> Any:
    """Return a copy of a (nested) frozen dataclass with dotted-path fields replaced.

    >>> with_overrides(SimulationConfig(), {"rates.house": 0.3}).rates.house
    0.3
    """
    nested: dict[str, dict[str, Any]] = {}
    direct: dict[str, Any] = {}
    for path, value in overrides.items():
        head, _, rest = path.partition(".")
        if not any(f.name == head for f in dataclasses.fields(config)):
            raise ConfigError(f"{type(config).__name__} has no field {head!r}")
        if rest:
            nested.setdefault(head, {})[rest] = value
        else:
            direct[head] = value
    for head, sub in nested.items():
        direct[head] = with_overrides(getattr(config, head), sub)
    return dataclasses.replace(config, **direct)
