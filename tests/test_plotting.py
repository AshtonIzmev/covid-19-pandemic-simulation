import matplotlib.pyplot as plt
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


@pytest.mark.parametrize("outcome", ["deaths", "attack_rate", "r_initial"])
def test_sweep_chart_renders_the_chosen_outcome(sweep, tmp_path, outcome):
    [path] = pl.draw(sweep, ["sweep"], tmp_path, outcome=outcome)
    assert path.name == f"variants-sweep-{outcome}.png"


def test_sweep_chart_rejects_unknown_outcomes(sweep, tmp_path):
    with pytest.raises(ValueError, match="unknown outcome"):
        pl.draw(sweep, ["sweep"], tmp_path, outcome="happiness")


def test_charts_must_fit_the_result(ensemble, sweep, tmp_path):
    with pytest.raises(ValueError, match="sweeps only offer"):
        pl.draw(sweep, ["population"], tmp_path)
    with pytest.raises(ValueError, match="only applies to sweeps"):
        pl.draw(ensemble, ["sweep"], tmp_path)


def test_duplicate_requests_are_drawn_once(ensemble, tmp_path):
    assert len(pl.draw(ensemble, ["pop", "population", "popu"], tmp_path)) == 1


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("population", "population"),
        ("pop", "population"),
        ("summ", "summary"),
        ("R0d", "reproduction"),
        ("R0", "reproduction"),
        ("exa", "examples"),
        ("metasimu", "sweep"),
        ("variants", "sweep"),
        ("lock", "lockdown"),
        ("hosp", "hospitalized"),
        ("rep", "reproduction"),
        ("pla", "places"),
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


def test_reproduction_chart_reports_the_initial_reproduction_number():
    scenario = get_scenario(-1)
    config = scenario.configure({"population.n_individuals": 500, "n_days": 60})
    fig = pl.plot_reproduction(run_scenario(scenario, config, {}, n_runs=2, seed=1))
    assert "initial R" in fig.axes[0].get_title()


def test_places_chart_shows_the_share_of_each_place(ensemble):
    fig = pl.plot_places(ensemble)
    labels = [t.get_text() for t in fig.axes[0].get_legend().get_texts()]
    assert labels[0].startswith("Home (")
    shares = [float(label.split("(")[1].rstrip("%)")) for label in labels]
    assert sum(shares) == pytest.approx(100, abs=3)


def test_examples_grid_adapts_to_few_runs(ensemble, tmp_path):
    single = type(ensemble)(
        ensemble.scenario,
        series={k: v[:1] for k, v in ensemble.series.items()},
        outcomes={k: v[:1] for k, v in ensemble.outcomes.items()},
        metadata=ensemble.metadata,
    )
    fig = pl.plot_examples(single)
    assert sum(ax.get_visible() for ax in fig.axes) == 1
    assert pl.plot_reproduction(single) is not None
