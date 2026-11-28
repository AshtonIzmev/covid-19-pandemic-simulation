"""Animated map of one run: every individual drawn next to their home, coloured by status."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

import numpy as np

from pandemic_simulation.plotting import COLORS
from pandemic_simulation.population import Population
from pandemic_simulation.results import RunResult
from pandemic_simulation.state import Status

if TYPE_CHECKING:
    from matplotlib.animation import FuncAnimation
    from matplotlib.artist import Artist
    from matplotlib.figure import Figure

STATUS_COLORS = {
    Status.HEALTHY: COLORS["healthy"],
    Status.INFECTED: COLORS["infected"],
    Status.IMMUNE: COLORS["immune"],
    Status.DEAD: COLORS["dead"],
    Status.HOSPITALIZED: COLORS["hospitalized"],
    Status.ISOLATED: COLORS["isolated"],
}


def build_animation(
    population: Population, run: RunResult, *, jitter: float = 0.004, seed: int = 0
) -> tuple[Figure, FuncAnimation]:
    """Animate a run recorded with ``record_history=True``."""
    import matplotlib.pyplot as plt
    from matplotlib.animation import FuncAnimation
    from matplotlib.colors import ListedColormap

    if run.history is None:
        raise ValueError("the run was not recorded with record_history=True")
    history = run.history
    rng = np.random.default_rng(seed)
    positions = population.house_positions[population.house_of] + rng.normal(0, jitter, (population.n_individuals, 2))
    cmap = ListedColormap([STATUS_COLORS[s] for s in Status])

    fig, ax = plt.subplots(figsize=(9, 9), layout="constrained")
    ax.scatter(
        population.store_positions[:, 0],
        population.store_positions[:, 1],
        marker="s",
        s=30,
        c="#FFCB47",
        label="Store",
        zorder=1,
    )
    ax.scatter(
        population.workplace_positions[:, 0],
        population.workplace_positions[:, 1],
        marker="^",
        s=12,
        c="#593C8F",
        alpha=0.4,
        label="Workplace",
        zorder=1,
    )
    dots = ax.scatter(
        positions[:, 0], positions[:, 1], s=4, c=history[0], cmap=cmap, vmin=0, vmax=len(Status) - 1, zorder=2
    )
    for status in Status:
        ax.scatter([], [], s=20, c=STATUS_COLORS[status], label=status.name.capitalize())
    ax.set(xlim=(0, 1), ylim=(0, 1), xticks=[], yticks=[], aspect="equal")
    ax.legend(loc="upper right", fontsize="small", framealpha=0.8)
    title = ax.set_title("")

    def update(day: int) -> tuple[Artist, ...]:
        dots.set_array(history[day])
        title.set_text(f"Day {day} — {int(run.series['dead'][day])} dead, {int(run.series['infected'][day])} infected")
        return dots, title

    return fig, FuncAnimation(fig, update, frames=history.shape[0], interval=120, blit=False)


def save_animation(fig: Figure, animation: FuncAnimation, path: Path, fps: int = 8) -> Path:
    """Save as GIF (always available) or any format a matplotlib writer supports for the suffix."""
    import matplotlib.pyplot as plt
    from matplotlib.animation import PillowWriter

    path.parent.mkdir(parents=True, exist_ok=True)
    if path.suffix.lower() == ".gif":
        animation.save(path, writer=PillowWriter(fps=fps), dpi=80)
    else:
        animation.save(path, fps=fps, dpi=80)
    plt.close(fig)
    return path
