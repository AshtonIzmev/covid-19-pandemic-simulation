import numpy as np
import pytest

from pandemic_simulation import SimulationConfig, simulate
from pandemic_simulation.animation import build_animation, save_animation
from pandemic_simulation.engine import Policy


@pytest.fixture
def recorded(town):
    config = SimulationConfig(population=town.config, n_days=5, initial_infections=50)
    return simulate(town, config, Policy(), np.random.default_rng(0), record_history=True)


def test_saves_one_frame_per_day_showing_that_days_statuses(town, recorded, tmp_path):
    from PIL import Image

    fig, animation = build_animation(town, recorded)
    path = save_animation(fig, animation, tmp_path / "sub" / "run.gif", fps=4)
    with Image.open(path) as gif:
        assert gif.n_frames == 5
    animation._func(3)  # redraw day 3
    dots = fig.axes[0].collections[2]
    np.testing.assert_array_equal(dots.get_array(), recorded.history[3])
    assert fig.axes[0].get_title().startswith("Day 3")


def test_needs_a_recorded_history(town):
    config = SimulationConfig(population=town.config, n_days=2)
    run = simulate(town, config, Policy(), np.random.default_rng(0))
    with pytest.raises(ValueError, match="record_history"):
        build_animation(town, run)
