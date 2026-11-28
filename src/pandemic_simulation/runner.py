"""Run ensembles of independent simulations, serially or across processes.

Seeding
-------
A single integer seed determines everything. It is expanded with
:class:`numpy.random.SeedSequence` into one stream for the population and one
independent stream per run, so results do not depend on
the number of worker processes or on the order in which runs finish.
"""

from __future__ import annotations

import dataclasses
import os
from collections.abc import Callable, Mapping, Sequence
from concurrent.futures import ProcessPoolExecutor, as_completed
from dataclasses import dataclass
from typing import Any

import numpy as np

from pandemic_simulation._arrays import FloatArray
from pandemic_simulation.config import ConfigError, SimulationConfig, with_overrides
from pandemic_simulation.engine import simulate
from pandemic_simulation.population import Population, build_population
from pandemic_simulation.results import EnsembleResult, RunResult, SweepResult
from pandemic_simulation.scenarios import Scenario, get_scenario

ProgressCallback = Callable[[int, int], None]


def resolve_workers(workers: int) -> int:
    """``N > 0`` uses N processes, ``0`` one, and ``-N`` all CPUs but N."""
    available = os.cpu_count() or 1
    if workers < 0:
        return max(available + workers, 1)
    return max(min(workers, available), 1)


def population_for(config: SimulationConfig, seed: int) -> Population:
    """The population every run of ``seed`` uses."""
    population_seed, _ = np.random.SeedSequence(seed).spawn(2)
    return build_population(config.population, np.random.default_rng(population_seed))


def run_seeds(seed: int, n_runs: int) -> list[np.random.SeedSequence]:
    """Independent seed sequences of the first ``n_runs`` runs of ``seed``."""
    _, runs_seed = np.random.SeedSequence(seed).spawn(2)
    return runs_seed.spawn(n_runs)


@dataclass(frozen=True)
class _Job:
    run: int
    config: SimulationConfig
    seed: np.random.SeedSequence


# Set once per worker process by _init_worker, so the population is shipped once.
_worker_context: tuple[Population, int, Mapping[str, Any]] | None = None


def _init_worker(population: Population, scenario_id: int, params: Mapping[str, Any]) -> None:
    global _worker_context
    _worker_context = (population, scenario_id, params)


def _run_job(job: _Job, population: Population, scenario_id: int, params: Mapping[str, Any]) -> tuple[_Job, RunResult]:
    policy = get_scenario(scenario_id).make_policy(params)
    return job, simulate(population, job.config, policy, np.random.default_rng(job.seed))


def _execute_in_worker(job: _Job) -> tuple[_Job, RunResult]:
    if _worker_context is None:  # pragma: no cover - guarded by the pool initializer
        raise RuntimeError("worker process was not initialised")
    return _run_job(job, *_worker_context)


def provenance(scenario: Scenario, config: SimulationConfig, params: Mapping[str, Any], seed: int) -> dict[str, Any]:
    """Everything needed to reproduce a result, stored with it."""
    from pandemic_simulation import __version__

    return {
        "scenario_id": scenario.id,
        "params": dict(params),
        "seed": seed,
        "version": __version__,
        "n_individuals": config.population.n_individuals,
        "icu_beds": config.icu_beds,
        "icu_fraction": config.disease.icu_fraction,
        "config": dataclasses.asdict(config),
    }


def run_ensemble(
    scenario: Scenario,
    config: SimulationConfig,
    params: Mapping[str, Any],
    *,
    n_runs: int = 1,
    seed: int = 42,
    workers: int = 1,
    population: Population | None = None,
    progress: ProgressCallback | None = None,
) -> EnsembleResult:
    """Run ``n_runs`` independent simulations of a scenario with one configuration.

    With ``workers != 1``, scripts must call this under
    ``if __name__ == "__main__":``, as for any process pool on platforms that
    start workers by re-importing the main module (macOS, Windows).
    """
    if n_runs < 1:
        raise ValueError(f"n_runs must be >= 1, got {n_runs}")
    population = population or population_for(config, seed)
    jobs = [_Job(run, config, run_seed) for run, run_seed in enumerate(run_seeds(seed, n_runs))]
    results = _run_jobs(jobs, population, scenario.id, params, resolve_workers(workers), progress)
    ordered = [result for _, result in sorted(results, key=lambda jr: jr[0].run)]
    return EnsembleResult.from_runs(scenario.name, ordered, provenance(scenario, config, params, seed))


def run_sweep(
    scenario: Scenario,
    variants: Sequence[tuple[float, SimulationConfig]],
    params: Mapping[str, Any],
    parameter: str,
    *,
    n_runs: int = 1,
    seed: int = 42,
    workers: int = 1,
    progress: ProgressCallback | None = None,
) -> SweepResult:
    """Run an ensemble for each ``(value, config)`` variant.

    Every variant reuses the same run seeds (common random numbers), so
    differences between variants are not blurred by unrelated noise. The
    population is rebuilt only when a variant changes its structure.
    """
    if not variants:
        raise ValueError("a sweep needs at least one value")
    total = n_runs * len(variants)
    outcomes: dict[str, FloatArray] = {}
    population: Population | None = None
    for index, (_, config) in enumerate(variants):
        if population is None or population.config != config.population:
            population = population_for(config, seed)

        def report(done: int, _: int, offset: int = index * n_runs) -> None:
            if progress is not None:
                progress(offset + done, total)

        ensemble = run_ensemble(
            scenario, config, params, n_runs=n_runs, seed=seed, workers=workers, population=population, progress=report
        )
        for name, values in ensemble.outcomes.items():
            outcomes.setdefault(name, np.zeros((n_runs, len(variants))))[:, index] = values
    metadata = provenance(scenario, variants[0][1], params, seed) | {"parameter": parameter}
    return SweepResult(
        scenario=scenario.name,
        parameter=parameter,
        values=np.array([value for value, _ in variants], dtype=float),
        outcomes=outcomes,
        metadata=metadata,
    )


def sweep_values(config: SimulationConfig, path: str, values: Sequence[float]) -> list[tuple[float, SimulationConfig]]:
    """Variants of ``config`` with the dotted field ``path`` set to each value (ints kept as ints)."""
    current: Any = config
    for part in path.split("."):
        if not dataclasses.is_dataclass(current) or not hasattr(current, part):
            raise ConfigError(f"{path!r} is not a configuration field")
        current = getattr(current, part)
    if isinstance(current, tuple) or dataclasses.is_dataclass(current):
        raise ConfigError(f"{path!r} is not a numeric field; sweep a scalar such as 'rates.house'")
    if isinstance(current, int) and not isinstance(current, bool):
        if any(float(v) != int(v) for v in values):
            raise ConfigError(f"{path!r} takes whole numbers, got {list(values)}")
        return [(float(v), with_overrides(config, {path: int(v)})) for v in values]
    return [(float(v), with_overrides(config, {path: float(v)})) for v in values]


def run_scenario(
    scenario: Scenario,
    config: SimulationConfig,
    params: Mapping[str, Any],
    *,
    n_runs: int = 1,
    seed: int = 42,
    workers: int = 1,
    n_variants: int = 5,
    population: Population | None = None,
    progress: ProgressCallback | None = None,
) -> EnsembleResult | SweepResult:
    """Run a scenario: an ensemble, or a sweep for scenarios that define one (variants)."""
    if scenario.sweep is None:
        return run_ensemble(
            scenario,
            config,
            params,
            n_runs=n_runs,
            seed=seed,
            workers=workers,
            population=population,
            progress=progress,
        )
    if n_variants < 1:
        raise ValueError(f"n_variants must be >= 1, got {n_variants}")
    return run_sweep(
        scenario,
        scenario.sweep(config, params, n_variants),
        params,
        scenario.sweep_parameter,
        n_runs=n_runs,
        seed=seed,
        workers=workers,
        progress=progress,
    )


def _run_jobs(
    jobs: list[_Job],
    population: Population,
    scenario_id: int,
    params: Mapping[str, Any],
    workers: int,
    progress: ProgressCallback | None,
) -> list[tuple[_Job, RunResult]]:
    done: list[tuple[_Job, RunResult]] = []

    def finished(item: tuple[_Job, RunResult]) -> None:
        done.append(item)
        if progress is not None:
            progress(len(done), len(jobs))

    if workers == 1 or len(jobs) == 1:
        for job in jobs:
            finished(_run_job(job, population, scenario_id, params))
        return done

    with ProcessPoolExecutor(
        max_workers=min(workers, len(jobs)), initializer=_init_worker, initargs=(population, scenario_id, params)
    ) as pool:
        for future in as_completed([pool.submit(_execute_in_worker, job) for job in jobs]):
            finished(future.result())
    return done
