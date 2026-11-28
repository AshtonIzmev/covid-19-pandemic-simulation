import matplotlib.pyplot as plt
import numpy as np
import pytest

from pandemic_simulation import get_scenario, run_scenario
from pandemic_simulation import plotting as pl


@pytest.fixture(scope="module")
def ensemble():
    scenario = get_scenario(-1)
    return run_scenario(
        scenario, scenario.configure({"population.n_individuals": 500, "n_days": 20}), {}, n_runs=4, seed=1
    )


@pytest.fixture(scope="module")
def sweep():
    scenario = get_scenario(10)
    config = scenario.configure({"population.n_individuals": 400, "n_days": 15})
    return run_scenario(scenario, config, scenario.parse_parameters(["-1", "M", "false"]), n_runs=2, n_variants=3)


@pytest.mark.parametrize("chart", sorted(pl.ENSEMBLE_PLOTS))
def test_every_ensemble_chart_renders_to_a_png(ensemble, chart, tmp_path):
    [path] = pl.draw(ensemble, [chart], tmp_path)
    assert path == tmp_path / f"just-a-flu-{chart}.png"
    assert path.stat().st_size > 1000


def test_variant_chart_renders(sweep, tmp_path):
    [path] = pl.draw(sweep, ["variants"], tmp_path)
    assert path.name == "variants-variants.png"


def test_charts_must_fit_the_result(ensemble, sweep, tmp_path):
    with pytest.raises(ValueError, match="variant sweeps only offer"):
        pl.draw(sweep, ["population"], tmp_path)
    with pytest.raises(ValueError, match="only applies to variant sweeps"):
        pl.draw(ensemble, ["variants"], tmp_path)


def test_duplicate_requests_are_drawn_once(ensemble, tmp_path):
    assert len(pl.draw(ensemble, ["pop", "population", "popu"], tmp_path)) == 1


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("population", "population"),
        ("pop", "population"),
        ("summ", "summary"),
        ("R0d", "r-daily"),
        ("R0", "r-sliding"),
        ("exa", "examples"),
        ("metasimu", "variants"),
        ("lock", "lockdown"),
        ("hosp", "hospitalized"),
        ("r-s", "r-sliding"),
    ],
)
def test_chart_names_accept_prefixes_and_legacy_names(name, expected):
    assert pl.resolve_chart(name) == expected


@pytest.mark.parametrize("name", ["zzz", "r-"])
def test_unknown_or_ambiguous_chart_names_are_rejected(name):
    with pytest.raises(ValueError, match="unknown or ambiguous"):
        pl.resolve_chart(name)


def test_show_displays_instead_of_saving(ensemble, monkeypatch):
    shown = []
    monkeypatch.setattr(plt, "show", lambda: shown.append(True))
    assert pl.draw(ensemble, ["new"], None) == [None]
    assert shown == [True]


def test_representative_runs_span_the_death_range(ensemble):
    runs = pl.representative_runs(ensemble, count=2)
    deaths = ensemble.final("dead")
    assert deaths[runs[0]] == deaths.min()
    assert deaths[runs[-1]] == deaths.max()


def test_sliding_reproduction_window(ensemble):
    values = pl.sliding_reproduction(ensemble, window=5)
    assert values.shape == (4, 16)
    expected = ensemble["new_cases"][0, :5].sum() / (1 + ensemble["contagious"][0, :5]).max()
    assert values[0, 0] == pytest.approx(expected)
    with pytest.raises(ValueError, match="longer than the simulation"):
        pl.sliding_reproduction(ensemble, window=50)


def test_sliding_chart_names_the_window_it_used(ensemble):
    fig = pl.plot_r_sliding(ensemble, window=30)  # longer than the 20 simulated days
    assert fig.axes[0].get_ylabel() == "20-day sliding reproduction number"


def test_examples_grid_adapts_to_few_runs(ensemble, tmp_path):
    single = type(ensemble)(ensemble.scenario, {k: v[:1] for k, v in ensemble.series.items()}, {}, ensemble.metadata)
    fig = pl.plot_examples(single)
    assert sum(ax.get_visible() for ax in fig.axes) == 1
    assert np.isfinite(pl.sliding_reproduction(single, 5)).all()
