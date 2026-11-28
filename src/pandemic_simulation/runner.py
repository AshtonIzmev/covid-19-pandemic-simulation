"""Run ensembles of independent simulations, serially or across processes.

Seeding
-------
A single integer seed determines everything. It is expanded with
:class:`numpy.random.SeedSequence` into one stream for the population and one
independent stream per run (and per variant), so results do not depend on
the number of worker processes or on the order in which runs finish.
"""

from __future__ import annotations

import os
from collections.abc import Callable, Mapping
from concurrent.futures import ProcessPoolExecutor, as_completed
from dataclasses import dataclass
from typing import Any

import numpy as np

from pandemic_simulation.config import SimulationConfig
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
    variant: int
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
    """Run ``n_runs`` independent simulations of a scenario.

    Returns an :class:`EnsembleResult`, or a :class:`SweepResult` for scenarios
    that sweep over variants. With ``workers != 1``, scripts must call this
    under ``if __name__ == "__main__":``, as for any process pool on platforms
    that start workers by re-importing the main module (macOS, Windows).
    """
    if n_runs < 1:
        raise ValueError(f"n_runs must be >= 1, got {n_runs}")
    if scenario.sweep is not None and n_variants < 1:
        raise ValueError(f"n_variants must be >= 1, got {n_variants}")
    population = population or population_for(config, seed)
    seeds = run_seeds(seed, n_runs)

    if scenario.sweep is not None:
        variants = scenario.sweep(config, params, n_variants)
        jobs = [
            _Job(run, v, variant_config, variant_seed)
            for run, run_seed in enumerate(seeds)
            for v, ((_, variant_config), variant_seed) in enumerate(
                zip(variants, run_seed.spawn(len(variants)), strict=True)
            )
        ]
    else:
        jobs = [_Job(run, 0, config, run_seed) for run, run_seed in enumerate(seeds)]

    results = _run_jobs(jobs, population, scenario.id, params, resolve_workers(workers), progress)
    metadata = {
        "scenario_id": scenario.id,
        "params": dict(params),
        "seed": seed,
        "n_individuals": population.n_individuals,
        "available_beds": config.available_beds,
    }

    if scenario.sweep is not None:
        deaths = np.zeros((n_runs, len(variants)))
        for job, result in results:
            deaths[job.run, job.variant] = result.series["dead"][-1]
        return SweepResult(
            scenario=scenario.name,
            parameter=scenario.sweep_parameter,
            values=np.array([label for label, _ in variants]),
            deaths=deaths,
            metadata=metadata,
        )
    ordered = [result for _, result in sorted(results, key=lambda jr: jr[0].run)]
    return EnsembleResult.from_runs(scenario.name, ordered, metadata)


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
