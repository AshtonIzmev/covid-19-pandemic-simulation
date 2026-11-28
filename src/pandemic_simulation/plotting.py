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
from pandemic_simulation.results import EnsembleResult, SweepResult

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


def _title(result: EnsembleResult) -> str:
    return f"Average of {result.n_runs} runs" if result.n_runs > 1 else "Single run"


def plot_population(result: EnsembleResult) -> Figure:
    """Average number of individuals in each health status, day by day."""
    fig, axes = _figure()
    _population_axes(axes[0, 0], result, {s: result.mean(s) for s in POPULATION_STACK}, _title(result))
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
    beds, share = result.metadata.get("icu_beds"), result.metadata.get("icu_fraction")
    if beds is not None and share:
        ax.axhline(beds / share, color=COLORS["accent"], linestyle="--", label="Intensive care saturated above")
    ax.set_title("Hospitalised patients (mean ± standard error)")
    ax.legend()
    return fig


def plot_summary(result: EnsembleResult) -> Figure:
    fig, axes = _figure(3, 1, size=(12, 12))
    _population_axes(axes[0, 0], result, {s: result.mean(s) for s in POPULATION_STACK}, _title(result))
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


def plot_reproduction(result: EnsembleResult) -> Figure:
    """Case reproduction number of each day's infection cohort, from the transmission tree."""
    fig, axes = _figure()
    ax = axes[0, 0]
    days = np.arange(result.n_days)
    low, high = result.band("r_effective")
    ax.fill_between(days, low, high, color=COLORS["healthy"], alpha=0.2, linewidth=0, label="95% of runs")
    ax.plot(days, result.mean("r_effective"), ".-", markersize=4, color=COLORS["healthy"], label="Mean over runs")
    ax.axhline(1.0, color=COLORS["accent"], label="Epidemic threshold")
    initial = result.summary().get("r_initial")
    title = "Reproduction number of each day's infections"
    if initial is not None and initial.n:
        title += f" — initial R {initial.mean:.2f} [{initial.low:.2f}, {initial.high:.2f}]"
    ax.set(xlim=(0, result.n_days - 1), xlabel="Day of infection", ylabel="Secondary infections per case", title=title)
    ax.legend()
    return fig


PLACE_LABELS = {
    "infections_house": "Home",
    "infections_transport": "Transport",
    "infections_work": "Work",
    "infections_store": "Stores",
    "infections_other": "Imported or deliberate",
}
PLACE_COLORS = ["#3F88C5", "#E09F3E", "#9E2A2B", "#540B0E", "#808080"]


def plot_places(result: EnsembleResult) -> Figure:
    """Where infections happen, day by day (mean over runs)."""
    fig, axes = _figure()
    ax = axes[0, 0]
    means = [result.mean(name) for name in PLACE_LABELS]
    totals = np.array([m.sum() for m in means])
    shares = 100 * totals / max(totals.sum(), 1)
    labels = [f"{label} ({share:.0f}%)" for label, share in zip(PLACE_LABELS.values(), shares, strict=True)]
    ax.stackplot(np.arange(result.n_days), *means, labels=labels, colors=PLACE_COLORS, alpha=0.9)
    ax.set(xlim=(0, result.n_days - 1), xlabel=DAY_LABEL, ylabel="New infections", title="Where infections happen")
    ax.legend(loc="upper right")
    return fig


def plot_lockdown(result: EnsembleResult) -> Figure:
    fig, axes = _figure()
    _mean_with_error(axes[0, 0], result, "lockdown", COLORS["healthy"], "Lockdown level", bars=False)
    axes[0, 0].set_title(f"Lockdown level — total area {result.mean('lockdown').sum():.2f}")
    return fig


def plot_sweep(result: SweepResult, outcome: str = "deaths") -> Figure:
    """An outcome as a function of the swept parameter: mean and 95% range across runs."""
    from pandemic_simulation.analysis import OUTCOME_LABELS

    estimates = result.summary()[outcome]
    mean = np.array([e.mean for e in estimates])
    low = np.array([e.low for e in estimates])
    high = np.array([e.high for e in estimates])
    fig, axes = _figure()
    ax = axes[0, 0]
    ax.fill_between(result.values, low, high, color=COLORS["new_cases"], alpha=0.25, linewidth=0, label="95% of runs")
    ax.plot(result.values, mean, "o-", color=COLORS["new_cases"], label="Mean over runs")
    label = OUTCOME_LABELS[outcome]
    ax.set(xlabel=result.parameter, ylabel=label, title=f"{label} as a function of {result.parameter}")
    ax.legend()
    return fig


EnsemblePlot = Callable[[EnsembleResult], "Figure"]

ENSEMBLE_PLOTS: dict[str, EnsemblePlot] = {
    "population": plot_population,
    "new": plot_new_cases,
    "hospitalized": plot_hospitalized,
    "summary": plot_summary,
    "examples": plot_examples,
    "reproduction": plot_reproduction,
    "places": plot_places,
    "lockdown": plot_lockdown,
}
SWEEP_PLOTS: dict[str, Callable[..., Figure]] = {"sweep": plot_sweep}

#: Names accepted by earlier versions of the command line.
LEGACY_NAMES = {
    "pop": "population",
    "hos": "hospitalized",
    "sum": "summary",
    "ex": "examples",
    "R0": "reproduction",
    "loc": "lockdown",
    "metasimu": "sweep",
    "variants": "sweep",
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


def draw(
    result: EnsembleResult | SweepResult,
    charts: Sequence[str],
    output_dir: Path | None,
    *,
    outcome: str = "deaths",
) -> list[Path | None]:
    """Draw the requested charts for a result; charts that do not apply to it raise ``ValueError``.

    ``outcome`` selects what a sweep chart shows.
    """
    outputs = []
    for chart in dict.fromkeys(resolve_chart(c) for c in charts):
        if isinstance(result, SweepResult):
            if chart not in SWEEP_PLOTS:
                raise ValueError(f"chart {chart!r} needs daily series; sweeps only offer {list(SWEEP_PLOTS)}")
            if outcome not in result.outcomes:
                raise ValueError(f"unknown outcome {outcome!r}, choose from {list(result.outcomes)}")
            outputs.append(render(plot_sweep(result, outcome), output_dir, f"{result.scenario}-{chart}-{outcome}"))
        else:
            if chart not in ENSEMBLE_PLOTS:
                raise ValueError(f"chart {chart!r} only applies to sweeps")
            outputs.append(render(ENSEMBLE_PLOTS[chart](result), output_dir, f"{result.scenario}-{chart}"))
    return outputs
