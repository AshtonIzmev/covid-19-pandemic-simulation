"""Result containers: one run, an ensemble of runs, and a parameter sweep."""

from __future__ import annotations

import json
import os
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
import numpy.typing as npt

from pandemic_simulation._arrays import FloatArray, IntArray
from pandemic_simulation.analysis import OUTCOME_LABELS, Estimate, estimate, nanmean

#: Daily series recorded for every run, at the end of each day.
METRICS: tuple[str, ...] = (
    "healthy",
    "infected",
    "hospitalized",
    "dead",
    "immune",
    "isolated",
    "contagious",
    "new_cases",
    # New infections by place (seeds excluded; "other" is imported or deliberate).
    "infections_house",
    "infections_transport",
    "infections_work",
    "infections_store",
    "infections_other",
    # Case reproduction number of the cohort infected that day (NaN when censored).
    "r_effective",
    # Lockdown intensity as reported by the scenario's policy.
    "lockdown",
)

#: Census series: every individual is in exactly one of these each day.
STATUS_SERIES = ("healthy", "infected", "hospitalized", "dead", "immune", "isolated")
PLACE_SERIES = ("infections_house", "infections_transport", "infections_work", "infections_store", "infections_other")


@dataclass(frozen=True)
class RunResult:
    """Daily series and headline outcomes of a single run."""

    series: Mapping[str, FloatArray]
    #: Headline outcomes, see :data:`pandemic_simulation.analysis.OUTCOME_LABELS`.
    outcomes: Mapping[str, float] = field(default_factory=dict)
    #: Scenario-specific series recorded through :meth:`DayContext.record`.
    extras: Mapping[str, FloatArray] = field(default_factory=dict)
    #: Wall time spent in each step, when the run was profiled.
    timings: Mapping[str, float] = field(default_factory=dict)
    #: ``(n_days, n_individuals)`` status at the end of each day, when recorded.
    history: npt.NDArray[np.int8] | None = None
    #: The transmission log (``day``, ``individual``, ``source_episode``, ``place``), when recorded.
    transmissions: Mapping[str, IntArray] | None = None

    @property
    def n_days(self) -> int:
        return int(self.series["healthy"].size)


def sem(values: FloatArray, axis: int = 0) -> FloatArray:
    """Standard error of the mean over ``axis``, ignoring NaN; zero with fewer than two values."""
    valid = ~np.isnan(values)
    n = valid.sum(axis=axis)
    mean = nanmean(values, axis=axis)
    centered = np.where(valid, values - np.expand_dims(mean, axis), 0.0)
    with np.errstate(invalid="ignore", divide="ignore"):
        result: FloatArray = np.where(
            n > 1, np.sqrt((centered**2).sum(axis=axis) / np.maximum(n - 1, 1) / np.maximum(n, 1)), 0.0
        )
    return result


@dataclass(frozen=True)
class EnsembleResult:
    """Several runs of the same scenario: daily series stacked as ``(n_runs, n_days)``."""

    scenario: str
    series: Mapping[str, FloatArray]
    #: Headline outcomes, one value per run.
    outcomes: Mapping[str, FloatArray] = field(default_factory=dict)
    extras: Mapping[str, FloatArray] = field(default_factory=dict)
    #: Provenance: scenario, parameters, seed, full configuration, package version.
    metadata: Mapping[str, Any] = field(default_factory=dict)

    @classmethod
    def from_runs(
        cls, scenario: str, runs: Sequence[RunResult], metadata: Mapping[str, Any] | None = None
    ) -> EnsembleResult:
        if not runs:
            raise ValueError("an ensemble needs at least one run")
        return cls(
            scenario=scenario,
            series={name: np.stack([r.series[name] for r in runs]) for name in METRICS},
            outcomes={name: np.array([r.outcomes[name] for r in runs]) for name in runs[0].outcomes},
            extras={name: np.stack([r.extras[name] for r in runs]) for name in runs[0].extras},
            metadata=dict(metadata or {}),
        )

    def __getitem__(self, name: str) -> FloatArray:
        return self.series[name] if name in self.series else self.extras[name]

    @property
    def n_runs(self) -> int:
        return int(self.series["healthy"].shape[0])

    @property
    def n_days(self) -> int:
        return int(self.series["healthy"].shape[1])

    @property
    def population_size(self) -> int:
        """Number of individuals, recovered from the first day's census."""
        return round(sum(float(self.series[s][0, 0]) for s in STATUS_SERIES))

    def mean(self, name: str) -> FloatArray:
        """Daily mean over runs, ignoring NaN (censored reproduction numbers)."""
        return nanmean(self[name])

    def sem(self, name: str) -> FloatArray:
        return sem(self[name])

    def band(self, name: str, coverage: float = 0.95) -> tuple[FloatArray, FloatArray]:
        """Daily range covering ``coverage`` of the runs (percentiles), NaN-aware."""
        values = self[name]
        tail = 50 * (1 - coverage)
        low = np.full(self.n_days, np.nan)
        high = np.full(self.n_days, np.nan)
        observed = ~np.isnan(values).all(axis=0)
        if observed.any():
            low[observed], high[observed] = np.nanpercentile(values[:, observed], [tail, 100 - tail], axis=0)
        return low, high

    def final(self, name: str) -> FloatArray:
        """Value of a series on the last day, one per run."""
        result: FloatArray = self[name][:, -1]
        return result

    def summary(self) -> dict[str, Estimate]:
        """Mean and 95% range across runs of every headline outcome."""
        return {name: estimate(self.outcomes[name]) for name in OUTCOME_LABELS if name in self.outcomes}

    def save(self, path: str | os.PathLike[str]) -> None:
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        payload: dict[str, Any] = {f"series/{k}": v for k, v in self.series.items()}
        payload |= {f"outcomes/{k}": v for k, v in self.outcomes.items()}
        payload |= {f"extras/{k}": v for k, v in self.extras.items()}
        payload["_meta"] = np.array(json.dumps({"scenario": self.scenario, **self.metadata}))
        np.savez_compressed(path, **payload)

    @classmethod
    def load(cls, path: str | os.PathLike[str]) -> EnsembleResult:
        with np.load(path) as data:
            meta = json.loads(str(data["_meta"]))

            def group(prefix: str) -> dict[str, FloatArray]:
                return {k.split("/", 1)[1]: data[k] for k in data.files if k.startswith(prefix + "/")}

            series, outcomes, extras = group("series"), group("outcomes"), group("extras")
        return cls(scenario=meta.pop("scenario"), series=series, outcomes=outcomes, extras=extras, metadata=meta)


@dataclass(frozen=True)
class SweepResult:
    """Headline outcomes of each run for each value of a swept parameter, ``(n_runs, n_values)``."""

    scenario: str
    parameter: str
    values: FloatArray
    outcomes: Mapping[str, FloatArray]
    metadata: Mapping[str, Any] = field(default_factory=dict)

    @property
    def n_runs(self) -> int:
        return int(self.deaths.shape[0])

    @property
    def deaths(self) -> FloatArray:
        return self.outcomes["deaths"]

    def summary(self) -> dict[str, list[Estimate]]:
        """For every outcome, its mean and 95% range across runs at each swept value."""
        return {
            name: [estimate(self.outcomes[name][:, i]) for i in range(self.values.size)]
            for name in OUTCOME_LABELS
            if name in self.outcomes
        }
