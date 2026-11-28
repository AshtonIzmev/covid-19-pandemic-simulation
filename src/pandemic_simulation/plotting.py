"""Charts for ensemble and sweep results.

Each ``plot_*`` function returns a :class:`matplotlib.figure.Figure` and has no
side effect; :func:`render` saves or shows it. Matplotlib is imported lazily
so that the simulation itself never needs a display backend.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from pathlib import Path
from typing import TYPE_CHECKING

import numpy as np

from pandemic_simulation._arrays import FloatArray
from pandemic_simulation.results import EnsembleResult, SweepResult, sem

if TYPE_CHECKING:
    from matplotlib.axes import Axes
    from matplotlib.figure import Figure

#: Colour of each health status, shared by every chart.
COLORS = {
    "dead": "#151515",
    "healthy": "#3F88C5",
    "infected": "#A63D40",
    "hospitalized": "#5000FA",
    "immune": "#90A959",
    "isolated": "#008080",
    "new_cases": "#44A1A0",
    "accent": "#DC143C",
}
POPULATION_STACK = ("dead", "healthy", "infected", "hospitalized", "immune", "isolated")
DAY_LABEL = "Days since first infection"


def _figure(nrows: int = 1, ncols: int = 1, size: tuple[float, float] = (12, 7)) -> tuple[Figure, np.ndarray]:
    import matplotlib.pyplot as plt

    fig, axes = plt.subplots(nrows, ncols, figsize=size, squeeze=False, layout="constrained")
    return fig, axes


def _death_share(result: EnsembleResult, dead: FloatArray) -> float:
    return 100.0 * float(dead[-1]) / max(result.population_size, 1)


def _population_axes(ax: Axes, result: EnsembleResult, series: dict[str, FloatArray], title: str) -> None:
    days = np.arange(result.n_days)
    ax.stackplot(
        days,
        *(series[s] for s in POPULATION_STACK),
        labels=[s.capitalize() for s in POPULATION_STACK],
        colors=[COLORS[s] for s in POPULATION_STACK],
        alpha=0.9,
    )
    ax.set(xlim=(0, result.n_days - 1), ylim=(0, result.population_size), ylabel="Individuals", xlabel=DAY_LABEL)
    ax.set_title(f"{title} — deaths {_death_share(result, series['dead']):.2f}% of the population")
    ax.legend(loc="upper right", framealpha=0.6, fontsize="small")


def _mean_with_error(ax: Axes, result: EnsembleResult, name: str, color: str, label: str, *, bars: bool) -> None:
    days = np.arange(result.n_days)
    mean, err = result.mean(name), result.sem(name)
    if bars:
        ax.bar(days, mean, yerr=err, color=color, alpha=0.6, ecolor="#808080", label=label)
    else:
        ax.plot(days, mean, color=color, label=label)
        ax.fill_between(days, mean - err, mean + err, color=color, alpha=0.25, linewidth=0)
    ax.set(xlim=(-0.5, result.n_days - 0.5), xlabel=DAY_LABEL, ylabel=label)


def plot_population(result: EnsembleResult) -> Figure:
    """Average number of individuals in each health status, day by day."""
    fig, axes = _figure()
    _population_axes(axes[0, 0], result, {s: result.mean(s) for s in POPULATION_STACK}, "Average epidemic")
    return fig


def plot_new_cases(result: EnsembleResult) -> Figure:
    fig, axes = _figure()
    _mean_with_error(axes[0, 0], result, "new_cases", COLORS["new_cases"], "New cases", bars=True)
    axes[0, 0].set_title("New infections per day (mean ± standard error)")
    return fig


def plot_hospitalized(result: EnsembleResult) -> Figure:
    fig, axes = _figure()
    ax = axes[0, 0]
    _mean_with_error(ax, result, "hospitalized", COLORS["hospitalized"], "Hospitalised", bars=True)
    beds = result.metadata.get("available_beds")
    if beds is not None:
        ax.axhline(beds, color=COLORS["accent"], linestyle="--", label="ICU capacity")
    ax.set_title("Hospitalised patients (mean ± standard error)")
    ax.legend()
    return fig


def plot_summary(result: EnsembleResult) -> Figure:
    fig, axes = _figure(3, 1, size=(12, 12))
    _population_axes(axes[0, 0], result, {s: result.mean(s) for s in POPULATION_STACK}, "Average epidemic")
    _mean_with_error(axes[1, 0], result, "new_cases", COLORS["new_cases"], "New cases", bars=True)
    _mean_with_error(axes[2, 0], result, "hospitalized", COLORS["hospitalized"], "Hospitalised", bars=True)
    return fig


def representative_runs(result: EnsembleResult, count: int = 9) -> list[int]:
    """Up to ``count`` runs spread evenly across the range of final death tolls."""
    order = np.argsort(result.final("dead"), kind="stable")
    picks = np.unique(np.linspace(0, order.size - 1, num=min(count, order.size)).round().astype(int))
    return [int(order[i]) for i in picks]


def plot_examples(result: EnsembleResult) -> Figure:
    """A grid of individual runs, from the mildest to the deadliest."""
    runs = representative_runs(result)
    ncols = min(3, len(runs))
    nrows = -(-len(runs) // ncols)
    fig, axes = _figure(nrows, ncols, size=(16, 4 * nrows))
    for ax, run in zip(axes.flat, runs, strict=False):  # the grid may have spare cells
        _population_axes(ax, result, {s: result[s][run] for s in POPULATION_STACK}, f"Run {run}")
        ax.title.set_fontsize("small")
        if ax is not axes.flat[0]:
            ax.get_legend().remove()
    for ax in list(axes.flat)[len(runs) :]:
        ax.set_visible(False)
    return fig


def sliding_reproduction(result: EnsembleResult, window: int = 14) -> FloatArray:
    """New cases over a sliding window divided by the peak contagious count in it, per run."""
    if window > result.n_days:
        raise ValueError(f"window ({window} days) is longer than the simulation ({result.n_days} days)")
    new = np.lib.stride_tricks.sliding_window_view(result["new_cases"], window, axis=1).sum(axis=2)
    peak = np.lib.stride_tricks.sliding_window_view(1 + result["contagious"], window, axis=1).max(axis=2)
    ratio: FloatArray = new / peak
    return ratio


def _reproduction_axes(ax: Axes, values: FloatArray, label: str, offset: int = 0) -> None:
    days = np.arange(values.shape[1]) + offset
    mean, err = values.mean(axis=0), sem(values)
    ax.plot(days, mean, color=COLORS["healthy"], label=label)
    ax.fill_between(days, mean - err, mean + err, color=COLORS["healthy"], alpha=0.25, linewidth=0)
    ax.axhline(1.0, color=COLORS["accent"], label="Equilibrium")
    ax.set(xlabel=DAY_LABEL, ylabel=label, title="Reproduction number")
    ax.legend()


def plot_r_daily(result: EnsembleResult) -> Figure:
    fig, axes = _figure()
    _reproduction_axes(axes[0, 0], result["r_daily"], "Daily new cases per contagious individual")
    return fig


def plot_r_sliding(result: EnsembleResult, window: int = 14) -> Figure:
    fig, axes = _figure()
    values = sliding_reproduction(result, min(window, result.n_days))
    _reproduction_axes(
        axes[0, 0], values, f"{window}-day sliding reproduction number", offset=min(window, result.n_days) - 1
    )
    return fig


def plot_lockdown(result: EnsembleResult) -> Figure:
    fig, axes = _figure()
    _mean_with_error(axes[0, 0], result, "lockdown", COLORS["healthy"], "Lockdown level", bars=False)
    axes[0, 0].set_title(f"Lockdown level — total area {result.mean('lockdown').sum():.2f}")
    return fig


def plot_variants(result: SweepResult) -> Figure:
    fig, axes = _figure()
    ax = axes[0, 0]
    positions = np.arange(result.values.size)
    ax.bar(
        positions,
        result.deaths.mean(axis=0),
        yerr=sem(result.deaths),
        color=COLORS["new_cases"],
        alpha=0.6,
        ecolor="#808080",
    )
    ax.set_xticks(positions, [f"{v:.2f}" for v in result.values])
    ax.set(xlabel=result.parameter.capitalize(), ylabel="Total deaths", title="Death toll by virus variant")
    return fig


EnsemblePlot = Callable[[EnsembleResult], "Figure"]

ENSEMBLE_PLOTS: dict[str, EnsemblePlot] = {
    "population": plot_population,
    "new": plot_new_cases,
    "hospitalized": plot_hospitalized,
    "summary": plot_summary,
    "examples": plot_examples,
    "r-daily": plot_r_daily,
    "r-sliding": plot_r_sliding,
    "lockdown": plot_lockdown,
}
SWEEP_PLOTS = {"variants": plot_variants}

#: Names accepted by earlier versions of the command line.
LEGACY_NAMES = {
    "pop": "population",
    "hos": "hospitalized",
    "sum": "summary",
    "ex": "examples",
    "R0d": "r-daily",
    "R0": "r-sliding",
    "loc": "lockdown",
    "metasimu": "variants",
}


def resolve_chart(name: str) -> str:
    """Map a chart name, unambiguous prefix or legacy name to its canonical name."""
    known = [*ENSEMBLE_PLOTS, *SWEEP_PLOTS]
    if name in known:
        return name
    legacy = [k for k in LEGACY_NAMES if name.startswith(k)]
    if legacy:
        return LEGACY_NAMES[max(legacy, key=len)]
    matches = [k for k in known if k.startswith(name)]
    if len(matches) == 1:
        return matches[0]
    raise ValueError(f"unknown or ambiguous chart {name!r}, choose from {known}")


def render(fig: Figure, output_dir: Path | None, filename: str) -> Path | None:
    """Save the figure as ``output_dir/filename.png``, or show it when ``output_dir`` is None."""
    import matplotlib.pyplot as plt

    if output_dir is None:
        plt.show()
        return None
    output_dir.mkdir(parents=True, exist_ok=True)
    path = output_dir / f"{filename}.png"
    fig.savefig(path, dpi=120)
    plt.close(fig)
    return path


def draw(result: EnsembleResult | SweepResult, charts: Sequence[str], output_dir: Path | None) -> list[Path | None]:
    """Draw the requested charts for a result; charts that do not apply to it raise ``ValueError``."""
    outputs = []
    for chart in dict.fromkeys(resolve_chart(c) for c in charts):
        if isinstance(result, SweepResult):
            if chart not in SWEEP_PLOTS:
                raise ValueError(f"chart {chart!r} needs daily series; variant sweeps only offer {list(SWEEP_PLOTS)}")
            fig = SWEEP_PLOTS[chart](result)
        else:
            if chart not in ENSEMBLE_PLOTS:
                raise ValueError(f"chart {chart!r} only applies to variant sweeps")
            fig = ENSEMBLE_PLOTS[chart](result)
        outputs.append(render(fig, output_dir, f"{result.scenario}-{chart}"))
    return outputs
