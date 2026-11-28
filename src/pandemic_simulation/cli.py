"""Command line interface: ``pandemic-sim`` / ``python -m pandemic_simulation``.

Options keep the spellings of earlier versions as aliases (``--nind``,
``--nrun``, ``--sce``, ``--extra-scenario-params``...) so published commands
keep working.
"""

from __future__ import annotations

import argparse
import logging
import sys
import time
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import numpy as np

from pandemic_simulation import __version__
from pandemic_simulation.config import Bounds, ConfigError, SimulationConfig
from pandemic_simulation.engine import simulate
from pandemic_simulation.plotting import ENSEMBLE_PLOTS, SWEEP_PLOTS
from pandemic_simulation.results import EnsembleResult, SweepResult
from pandemic_simulation.runner import population_for, run_scenario, run_seeds
from pandemic_simulation.scenarios import SCENARIOS, Scenario, get_scenario

log = logging.getLogger("pandemic_simulation")

#: Command line destination -> configuration field it overrides.
CONFIG_OPTIONS: dict[str, str] = {
    "individuals": "population.n_individuals",
    "houses_per_store": "population.houses_per_store",
    "store_choices": "population.store_choices",
    "grid_blocks": "population.grid_blocks",
    "transport_contact_cap": "population.transport_contact_cap",
    "days": "n_days",
    "initial_infections": "initial_infections",
    "icu_beds": "icu_beds_per_1k",
    "remote_work": "rates.remote_work",
    "store_preference": "rates.store_preference",
    "p_house": "rates.house",
    "p_work": "rates.work",
    "p_store": "rates.store",
    "p_transport": "rates.transport",
    "contagion_days": "disease.contagion_days",
    "hospitalization_days": "disease.hospitalization_days",
    "outcome_days": "disease.outcome_days",
    "immunity_days": "disease.immunity_days",
}


def _add_simulation_options(parser: argparse.ArgumentParser) -> None:
    run = parser.add_argument_group("run")
    run.add_argument(
        "-s",
        "--scenario",
        "--scenario-id",
        "--sce",
        type=int,
        default=0,
        help="scenario id, see `pandemic-sim list` (default: 0)",
    )
    run.add_argument(
        "-p",
        "--params",
        "--extra",
        "--extra-scenario-params",
        nargs="*",
        default=[],
        metavar="VALUE",
        help="the scenario's parameters, in order",
    )
    run.add_argument("--seed", "--random-seed", type=int, default=42, help="master random seed (default: 42)")

    town = parser.add_argument_group("town structure")
    town.add_argument("--individuals", "--nind", type=int, help="population size (default: 1000)")
    town.add_argument("--houses-per-store", "--sto-house", type=int, help="houses served by each store (default: 20)")
    town.add_argument("--store-choices", "--sto-nb", type=int, help="nearest stores a household may use (default: 3)")
    town.add_argument("--grid-blocks", "--nblock", type=int, help="commuting grid size per axis (default: 20)")
    town.add_argument("--transport-contact-cap", type=int, help="cap on commuting blocks and contacts (default: 10)")

    epi = parser.add_argument_group("epidemic")
    epi.add_argument("--days", "--nday", type=int, help="simulated days (default: 180)")
    epi.add_argument("--initial-infections", "--inn-infec", type=float, help="expected cases on day 0")
    epi.add_argument("--icu-beds", "--nbeds-icu", type=float, help="ICU beds per 1000 inhabitants (default: 0.085)")
    for name, alias, what in (
        ("contagion", "contagion", "incubation"),
        ("hospitalization", "hospitalization", "infection to hospitalisation"),
        ("outcome", "death", "infection to death or recovery"),
        ("immunity", "immunity", "immunity"),
    ):
        epi.add_argument(
            f"--{name}-days",
            f"--{alias}-bounds",
            type=float,
            nargs=2,
            metavar=("LOW", "HIGH"),
            help=f"range of {what} durations, in days",
        )

    rates = parser.add_argument_group("contact rates (scenario defaults apply when omitted)")
    rates.add_argument("--remote-work", type=float, help="probability that a worker stays home")
    rates.add_argument("--store-preference", "--sto-pref", type=float, help="probability of using the nearest store")
    rates.add_argument("--p-house", type=float, help="per-contact transmission probability at home")
    rates.add_argument("--p-work", type=float, help="... at work")
    rates.add_argument("--p-store", type=float, help="... in stores")
    rates.add_argument("--p-transport", type=float, help="... in public transport")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="pandemic-sim",
        description="Agent-based simulation of an epidemic in a synthetic town.",
        allow_abbrev=False,
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    verbosity = parser.add_mutually_exclusive_group()
    verbosity.add_argument("-q", "--quiet", action="store_true", help="only print errors")
    verbosity.add_argument("-v", "--verbose", action="store_true", help="print debug information")
    commands = parser.add_subparsers(dest="command", required=True)
    # allow_abbrev=False: abbreviated options break as soon as a new option shares their prefix.

    run = commands.add_parser("run", help="run a scenario and draw charts", allow_abbrev=False)
    _add_simulation_options(run)
    run.add_argument("-n", "--runs", "--nrun", type=int, default=1, help="number of independent runs (default: 1)")
    run.add_argument(
        "-j", "--workers", "--ncpu", type=int, default=1, help="worker processes; -N leaves N CPUs free (default: 1)"
    )
    run.add_argument("--variants", "--nvariant", type=int, default=5, help="variants in a sweep scenario (default: 5)")
    run.add_argument(
        "-d",
        "--draw",
        nargs="*",
        default=[],
        metavar="CHART",
        help=f"charts to draw: {', '.join([*ENSEMBLE_PLOTS, *SWEEP_PLOTS])}",
    )
    run.add_argument(
        "-o", "--output-dir", type=Path, default=Path("output"), help="where charts are saved (default: output)"
    )
    run.add_argument("--show", "--show-plot", action="store_true", help="display charts instead of saving them")
    run.add_argument("--save", type=Path, metavar="FILE.npz", help="save the daily series of every run")

    animate = commands.add_parser("animate", help="animate one run on the town map", allow_abbrev=False)
    _add_simulation_options(animate)
    animate.add_argument("-o", "--output", type=Path, default=Path("output/animation.gif"), help="GIF or video file")
    animate.add_argument("--fps", type=int, default=8)

    bench = commands.add_parser(
        "benchmark", help="time the population build and each step of one run", allow_abbrev=False
    )
    _add_simulation_options(bench)

    commands.add_parser("list", help="list scenarios and their parameters", allow_abbrev=False)
    return parser


def _overrides(args: argparse.Namespace) -> dict[str, Any]:
    overrides: dict[str, Any] = {}
    for dest, path in CONFIG_OPTIONS.items():
        value = getattr(args, dest)
        if value is not None:
            overrides[path] = Bounds(*value) if isinstance(value, list) else value
    return overrides


def _prepare(args: argparse.Namespace) -> tuple[Scenario, SimulationConfig, dict[str, Any]]:
    scenario = get_scenario(args.scenario)
    params = scenario.parse_parameters(args.params)
    overrides = _overrides(args)
    if scenario.controls_rates and any(k.startswith("rates.") for k in overrides):
        log.warning(
            "scenario %d sets contact rates itself: --remote-work, --store-preference and --p-* are ignored",
            scenario.id,
        )
    return scenario, scenario.configure(overrides), params


def _progress(done: int, total: int) -> None:
    if log.isEnabledFor(logging.INFO) and sys.stderr.isatty():
        print(f"\rruns {done}/{total}", end="\n" if done == total else "", file=sys.stderr, flush=True)


def command_run(args: argparse.Namespace) -> int:
    from pandemic_simulation.plotting import draw

    scenario, config, params = _prepare(args)
    log.info(
        "scenario %d (%s): %d runs of %d days, %d individuals",
        scenario.id,
        scenario.name,
        args.runs,
        config.n_days,
        config.population.n_individuals,
    )
    start = time.perf_counter()
    result = run_scenario(
        scenario,
        config,
        params,
        n_runs=args.runs,
        seed=args.seed,
        workers=args.workers,
        n_variants=args.variants,
        progress=_progress,
    )
    log.info("simulated in %.2f s", time.perf_counter() - start)
    _log_summary(result)
    if args.save:
        if not isinstance(result, EnsembleResult):
            raise ConfigError("--save only supports daily series, not variant sweeps")
        result.save(args.save)
        log.info("saved %s", args.save)
    for path in draw(result, args.draw, None if args.show else args.output_dir):
        if path is not None:
            log.info("wrote %s", path)
    return 0


def _log_summary(result: EnsembleResult | SweepResult) -> None:
    if isinstance(result, SweepResult):
        for value, deaths in zip(result.values, result.deaths.mean(axis=0), strict=True):
            log.info("%s %.2f: %.1f deaths on average", result.parameter, value, deaths)
        return
    deaths = result.final("dead")
    carriers = result.final("infected") + result.final("hospitalized") + result.final("isolated")
    log.info(
        "deaths: %.1f ± %.1f (%.2f%% of the population), peak hospitalised: %.1f, carriers on the last day: %.1f",
        deaths.mean(),
        result.sem("dead")[-1],
        100 * deaths.mean() / result.population_size,
        result["hospitalized"].max(axis=1).mean(),
        carriers.mean(),
    )


def command_animate(args: argparse.Namespace) -> int:
    from pandemic_simulation.animation import build_animation, save_animation

    scenario, config, params = _prepare(args)
    if scenario.sweep is not None:
        raise ConfigError("variant sweeps cannot be animated; pick a scenario with daily series")
    population = population_for(config, args.seed)
    rng = np.random.default_rng(run_seeds(args.seed, 1)[0])
    run = simulate(population, config, scenario.make_policy(params), rng, record_history=True)
    fig, animation = build_animation(population, run)
    log.info("wrote %s", save_animation(fig, animation, args.output, fps=args.fps))
    return 0


def command_benchmark(args: argparse.Namespace) -> int:
    scenario, config, params = _prepare(args)
    start = time.perf_counter()
    population = population_for(config, args.seed)
    build = time.perf_counter() - start
    start = time.perf_counter()
    rng = np.random.default_rng(run_seeds(args.seed, 1)[0])
    run = simulate(population, config, scenario.make_policy(params), rng, profile=True)
    total = time.perf_counter() - start
    print(f"population of {population.n_individuals}: built in {build:.3f} s")
    print(f"{config.n_days} days of scenario {scenario.id}: {total:.3f} s")
    for step, seconds in sorted(run.timings.items(), key=lambda kv: -kv[1]):
        print(f"  {step:<12}{seconds:8.3f} s  {100 * seconds / total:5.1f}%")
    return 0


def command_list(_: argparse.Namespace) -> int:
    for scenario in SCENARIOS.values():
        print(f"{scenario.id:>3}  {scenario.name:<26}{scenario.summary}")
        for p in scenario.parameters:
            choices = f" {{{', '.join(p.choices)}}}" if p.choices else ""
            print(f"{'':31}- {p.name}{choices}: {p.help}")
    return 0


COMMANDS = {"run": command_run, "animate": command_animate, "benchmark": command_benchmark, "list": command_list}


def _configure_logging(level: int) -> None:
    """Plain messages on stderr, for this package only: the CLI must not reconfigure the root logger."""
    handler = logging.StreamHandler(sys.stderr)
    handler.setFormatter(logging.Formatter("%(message)s"))
    log.handlers[:] = [handler]
    log.setLevel(level)


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    _configure_logging(logging.ERROR if args.quiet else logging.DEBUG if args.verbose else logging.INFO)
    try:
        return COMMANDS[args.command](args)
    except (ConfigError, ValueError) as exc:
        log.error("error: %s", exc)
        return 2


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
