"""Command line interface: ``pandemic-sim`` / ``python -m pandemic_simulation``.

Configuration is layered, lowest precedence first: library defaults, the
scenario's settings, an experiment file (``--config``), ``--set PATH=VALUE``
assignments, then dedicated options such as ``--individuals``.

Options keep the spellings of earlier versions as aliases (``--nind``,
``--nrun``, ``--sce``, ``--extra-scenario-params``...) so published commands
keep working.
"""

from __future__ import annotations

import argparse
import json
import logging
import math
import sys
import time
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import numpy as np

from pandemic_simulation import __version__
from pandemic_simulation.analysis import OUTCOME_LABELS, Estimate
from pandemic_simulation.config import Bounds, ConfigError, SimulationConfig, load_overrides, parse_assignments
from pandemic_simulation.engine import simulate
from pandemic_simulation.plotting import ENSEMBLE_PLOTS, SWEEP_PLOTS
from pandemic_simulation.results import EnsembleResult, SweepResult
from pandemic_simulation.runner import population_for, run_scenario, run_seeds, run_sweep, sweep_values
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
    "latent_days": "disease.latent_days",
    "presymptomatic_days": "disease.presymptomatic_days",
    "hospitalization_days": "disease.hospitalization_days",
    "hospital_stay_days": "disease.hospital_stay_days",
    "recovery_days": "disease.recovery_days",
    "immunity_days": "disease.immunity_days",
    "isolation_compliance": "disease.isolation_compliance",
    "icu_fraction": "disease.icu_fraction",
    "subclinical_infectiousness": "disease.subclinical_infectiousness",
}


def _add_simulation_options(parser: argparse.ArgumentParser) -> None:
    run = parser.add_argument_group("scenario")
    run.add_argument(
        "-s", "--scenario", "--scenario-id", "--sce", type=int, default=0, help="scenario id, see `pandemic-sim list`"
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
    run.add_argument("-c", "--config", type=Path, metavar="FILE.toml", help="experiment file with configuration values")
    run.add_argument(
        "--set",
        action="append",
        default=[],
        metavar="PATH=VALUE",
        help="set any configuration field, e.g. --set disease.icu_fraction=0.25 --set disease.latent_days=3,6",
    )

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
    for flags, what in (
        (("--latent-days", "--contagion-days", "--contagion-bounds"), "infection to infectiousness"),
        (("--presymptomatic-days",), "infectiousness to symptom onset"),
        (("--hospitalization-days", "--hospitalization-bounds"), "infection to hospital admission"),
        (("--hospital-stay-days",), "hospital admission to death or discharge"),
        (("--recovery-days",), "infection to recovery, without hospital care"),
        (("--immunity-days", "--immunity-bounds"), "recovery to loss of immunity"),
    ):
        epi.add_argument(*flags, type=float, nargs=2, metavar=("LOW", "HIGH"), help=f"delay from {what}, in days")
    epi.add_argument("--isolation-compliance", type=float, help="share of symptomatic cases who self-isolate")
    epi.add_argument("--icu-fraction", type=float, help="share of hospitalised patients needing intensive care")
    epi.add_argument("--subclinical-infectiousness", type=float, help="relative infectiousness of asymptomatic cases")

    rates = parser.add_argument_group("contact rates (scenario defaults apply when omitted)")
    rates.add_argument("--remote-work", type=float, help="probability that a worker stays home")
    rates.add_argument("--store-preference", "--sto-pref", type=float, help="probability of using the nearest store")
    rates.add_argument("--p-house", type=float, help="per-contact transmission probability at home, per day")
    rates.add_argument("--p-work", type=float, help="... at work")
    rates.add_argument("--p-store", type=float, help="... in stores")
    rates.add_argument("--p-transport", type=float, help="... in public transport")


def _add_ensemble_options(parser: argparse.ArgumentParser) -> None:
    group = parser.add_argument_group("ensemble")
    group.add_argument("-n", "--runs", "--nrun", type=int, default=1, help="independent runs (default: 1)")
    group.add_argument(
        "-j", "--workers", "--ncpu", type=int, default=1, help="worker processes; -N leaves N CPUs free (default: 1)"
    )


def _add_output_options(parser: argparse.ArgumentParser, default_charts: list[str]) -> None:
    group = parser.add_argument_group("output")
    group.add_argument(
        "-d",
        "--draw",
        nargs="*",
        default=default_charts,
        metavar="CHART",
        help=f"charts to draw: {', '.join([*ENSEMBLE_PLOTS, *SWEEP_PLOTS])}",
    )
    group.add_argument("-o", "--output-dir", type=Path, default=Path("output"), help="where charts are saved")
    group.add_argument("--show", "--show-plot", action="store_true", help="display charts instead of saving them")
    group.add_argument("--summary", type=Path, metavar="FILE.json", help="write outcomes and provenance as JSON")
    group.add_argument(
        "--outcome", default="deaths", choices=list(OUTCOME_LABELS), help="outcome shown by sweep charts"
    )


def build_parser() -> argparse.ArgumentParser:
    # allow_abbrev=False everywhere: abbreviations break as soon as a new option shares their prefix.
    parser = argparse.ArgumentParser(
        prog="pandemic-sim",
        description="Agent-based simulation of an epidemic in a synthetic town.",
        allow_abbrev=False,
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    verbosity = parser.add_mutually_exclusive_group()
    verbosity.add_argument("-q", "--quiet", action="store_true", help="only print errors and results")
    verbosity.add_argument("-v", "--verbose", action="store_true", help="print debug information")
    commands = parser.add_subparsers(dest="command", required=True)

    run = commands.add_parser("run", help="run a scenario, summarise outcomes, draw charts", allow_abbrev=False)
    _add_simulation_options(run)
    _add_ensemble_options(run)
    run.add_argument("--variants", "--nvariant", type=int, default=5, help="variants of a sweep scenario (default: 5)")
    _add_output_options(run, default_charts=[])
    run.add_argument("--save", type=Path, metavar="FILE.npz", help="save the daily series of every run")

    sweep = commands.add_parser("sweep", help="run a scenario for several values of any parameter", allow_abbrev=False)
    _add_simulation_options(sweep)
    _add_ensemble_options(sweep)
    sweep.add_argument("--param", required=True, metavar="PATH", help="configuration field, e.g. rates.house")
    sweep.add_argument("--values", required=True, nargs="+", type=float, help="values to try")
    _add_output_options(sweep, default_charts=["sweep"])

    calibrate = commands.add_parser(
        "calibrate", help="scale transmission to reach a target initial reproduction number", allow_abbrev=False
    )
    _add_simulation_options(calibrate)
    _add_ensemble_options(calibrate)
    calibrate.add_argument("--target", type=float, required=True, help="target initial reproduction number, e.g. 2.5")

    animate = commands.add_parser("animate", help="animate one run on the town map", allow_abbrev=False)
    _add_simulation_options(animate)
    animate.add_argument("-o", "--output", type=Path, default=Path("output/animation.gif"), help="GIF or video file")
    animate.add_argument("--fps", type=int, default=8)

    bench = commands.add_parser("benchmark", help="time the population build and each step", allow_abbrev=False)
    _add_simulation_options(bench)

    commands.add_parser("list", help="list scenarios and their parameters", allow_abbrev=False)
    return parser


def _overrides(args: argparse.Namespace) -> dict[str, Any]:
    overrides: dict[str, Any] = load_overrides(args.config) if args.config else {}
    overrides |= parse_assignments(args.set)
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
        log.warning("scenario %d sets contact rates itself: contact rate options are ignored", scenario.id)
    return scenario, scenario.configure(overrides), params


def _progress(done: int, total: int) -> None:
    if log.isEnabledFor(logging.INFO) and sys.stderr.isatty():
        print(f"\rruns {done}/{total}", end="\n" if done == total else "", file=sys.stderr, flush=True)


def _format(value: float) -> str:
    if not math.isfinite(value):
        return "-"
    return f"{value:.3g}" if abs(value) < 10 else f"{value:,.0f}"


def format_summary(summary: dict[str, Estimate]) -> str:
    """A plain-text table: outcome, mean and 95% range across runs."""
    lines = [f"{'Outcome':<32}{'mean':>10}   95% of runs"]
    for name, e in summary.items():
        lines.append(f"{OUTCOME_LABELS[name]:<32}{_format(e.mean):>10}   [{_format(e.low)}, {_format(e.high)}]")
    return "\n".join(lines)


def _json_ready(value: Any) -> Any:
    if isinstance(value, float) and not math.isfinite(value):
        return None
    if isinstance(value, dict):
        return {k: _json_ready(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_ready(v) for v in value]
    return value


def _write_summary(path: Path, result: EnsembleResult | SweepResult) -> None:
    if isinstance(result, SweepResult):
        payload: dict[str, Any] = {
            "parameter": result.parameter,
            "values": result.values.tolist(),
            "outcomes": {k: [e.as_dict() for e in v] for k, v in result.summary().items()},
        }
    else:
        payload = {"runs": result.n_runs, "outcomes": {k: e.as_dict() for k, e in result.summary().items()}}
    payload["provenance"] = dict(result.metadata)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(_json_ready(payload), indent=2, default=str), encoding="utf-8")
    log.info("wrote %s", path)


def _report(args: argparse.Namespace, result: EnsembleResult | SweepResult) -> None:
    from pandemic_simulation.plotting import draw

    if isinstance(result, SweepResult):
        rows = result.summary()[args.outcome]
        print(f"{result.parameter:<24}{OUTCOME_LABELS[args.outcome]:>28}   95% of runs")
        for value, e in zip(result.values, rows, strict=True):
            print(f"{_format(float(value)):<24}{_format(e.mean):>28}   [{_format(e.low)}, {_format(e.high)}]")
    else:
        print(format_summary(result.summary()))
    if args.summary:
        _write_summary(args.summary, result)
    for path in draw(result, args.draw, None if args.show else args.output_dir, outcome=args.outcome):
        if path is not None:
            log.info("wrote %s", path)


def command_run(args: argparse.Namespace) -> int:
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
    if args.save:
        if not isinstance(result, EnsembleResult):
            raise ConfigError("--save only supports daily series, not sweeps")
        result.save(args.save)
        log.info("saved %s", args.save)
    _report(args, result)
    return 0


def command_sweep(args: argparse.Namespace) -> int:
    scenario, config, params = _prepare(args)
    if scenario.sweep is not None:
        raise ConfigError(f"scenario {scenario.id} is already a sweep; pick a scenario with daily series")
    if scenario.controls_rates and args.param.startswith("rates."):
        raise ConfigError(
            f"scenario {scenario.id} sets contact rates itself: sweeping {args.param} would have no effect"
        )
    variants = sweep_values(config, args.param, args.values)
    log.info("sweeping %s over %s: %d runs each", args.param, args.values, args.runs)
    start = time.perf_counter()
    result = run_sweep(
        scenario,
        variants,
        params,
        args.param,
        n_runs=args.runs,
        seed=args.seed,
        workers=args.workers,
        progress=_progress,
    )
    log.info("simulated in %.2f s", time.perf_counter() - start)
    _report(args, result)
    return 0


def command_calibrate(args: argparse.Namespace) -> int:
    from pandemic_simulation.calibration import calibrate_transmission

    scenario, config, params = _prepare(args)
    result = calibrate_transmission(
        scenario,
        config,
        params,
        args.target,
        n_runs=args.runs,
        seed=args.seed,
        workers=args.workers,
        on_evaluation=lambda scale, r: log.info("transmission x %.4f -> initial R %.3f", scale, r),
    )
    e = result.r_initial
    print(f"transmission factor: {result.scale:.4f}")
    print(f"initial R: {e.mean:.3f} [{e.low:.3f}, {e.high:.3f}] over {e.n} runs (target {result.target})")
    r = result.rates
    print(f"use: --p-house {r.house:.4g} --p-work {r.work:.4g} --p-store {r.store:.4g} --p-transport {r.transport:.4g}")
    if not result.converged:
        log.warning("did not converge within 5%% of the target: add runs or check that the target is reachable")
    return 0


def command_animate(args: argparse.Namespace) -> int:
    from pandemic_simulation.animation import build_animation, save_animation

    scenario, config, params = _prepare(args)
    if scenario.sweep is not None:
        raise ConfigError("sweeps cannot be animated; pick a scenario with daily series")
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


COMMANDS = {
    "run": command_run,
    "sweep": command_sweep,
    "calibrate": command_calibrate,
    "animate": command_animate,
    "benchmark": command_benchmark,
    "list": command_list,
}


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
    except (ConfigError, ValueError, OSError) as exc:
        log.error("error: %s", exc)
        return 2


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
