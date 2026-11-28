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

from pandemic_simulation._arrays import FloatArray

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
    #: New cases per contagious individual (``new / (1 + contagious)``), a daily reproduction proxy.
    "r_daily",
    #: Lockdown intensity as reported by the scenario's policy.
    "lockdown",
)


@dataclass(frozen=True)
class RunResult:
    """Daily series of a single run."""

    series: Mapping[str, FloatArray]
    #: Scenario-specific series recorded through :meth:`DayContext.record`.
    extras: Mapping[str, FloatArray] = field(default_factory=dict)
    #: Wall time spent in each step, when the run was profiled.
    timings: Mapping[str, float] = field(default_factory=dict)
    #: ``(n_days, n_individuals)`` status at the end of each day, when recorded.
    history: npt.NDArray[np.int8] | None = None

    @property
    def n_days(self) -> int:
        return int(self.series["healthy"].size)


def sem(values: FloatArray, axis: int = 0) -> FloatArray:
    """Standard error of the mean; zero when there is a single sample."""
    n = values.shape[axis]
    if n < 2:
        return np.zeros(np.delete(values.shape, axis))
    result: FloatArray = values.std(axis=axis, ddof=1) / np.sqrt(n)
    return result


@dataclass(frozen=True)
class EnsembleResult:
    """The daily series of several runs of the same scenario, stacked as ``(n_runs, n_days)``."""

    scenario: str
    series: Mapping[str, FloatArray]
    extras: Mapping[str, FloatArray] = field(default_factory=dict)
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
        alive_states = ("healthy", "infected", "hospitalized", "dead", "immune", "isolated")
        return round(sum(float(self.series[s][0, 0]) for s in alive_states))

    def mean(self, name: str) -> FloatArray:
        result: FloatArray = self[name].mean(axis=0)
        return result

    def sem(self, name: str) -> FloatArray:
        return sem(self[name])

    def final(self, name: str) -> FloatArray:
        """Value of a series on the last day, one per run."""
        result: FloatArray = self[name][:, -1]
        return result

    def save(self, path: str | os.PathLike[str]) -> None:
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        payload: dict[str, Any] = {f"series/{k}": v for k, v in self.series.items()}
        payload |= {f"extras/{k}": v for k, v in self.extras.items()}
        payload["_meta"] = np.array(json.dumps({"scenario": self.scenario, **self.metadata}))
        np.savez_compressed(path, **payload)

    @classmethod
    def load(cls, path: str | os.PathLike[str]) -> EnsembleResult:
        with np.load(path) as data:
            meta = json.loads(str(data["_meta"]))
            series = {k.split("/", 1)[1]: data[k] for k in data.files if k.startswith("series/")}
            extras = {k.split("/", 1)[1]: data[k] for k in data.files if k.startswith("extras/")}
        return cls(scenario=meta.pop("scenario"), series=series, extras=extras, metadata=meta)


@dataclass(frozen=True)
class SweepResult:
    """Final death toll of each run for each value of a swept parameter, ``(n_runs, n_values)``."""

    scenario: str
    parameter: str
    values: FloatArray
    deaths: FloatArray
    metadata: Mapping[str, Any] = field(default_factory=dict)

    @property
    def n_runs(self) -> int:
        return int(self.deaths.shape[0])
