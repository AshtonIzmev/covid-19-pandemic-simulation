"""The command line, driven exactly as a user would."""

import logging

import numpy as np
import pytest

from pandemic_simulation import EnsembleResult
from pandemic_simulation.cli import build_parser, main

SMALL = ["--individuals", "300", "--days", "15"]


@pytest.fixture(autouse=True)
def _in_tmp(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)


def test_run_draws_and_saves(tmp_path, caplog):
    caplog.set_level(logging.INFO)
    code = main(["run", *SMALL, "-s", "-1", "-n", "3", "--draw", "pop", "new", "--save", "out.npz"])
    assert code == 0
    assert sorted(p.name for p in (tmp_path / "output").iterdir()) == [
        "just-a-flu-new.png",
        "just-a-flu-population.png",
    ]
    assert EnsembleResult.load(tmp_path / "out.npz").n_runs == 3
    assert "deaths:" in caplog.text


def test_legacy_option_spellings_still_work(tmp_path):
    argv = [
        "run",
        "--nind",
        "300",
        "--nday",
        "15",
        "--nrun",
        "2",
        "--sce",
        "2",
        "--extra-scenario-params",
        "7",
        "1",
        "2",
        "--random-seed",
        "3",
        "--ncpu",
        "1",
        "--sto-pref",
        "0.9",
        "--death-bounds",
        "8",
        "31",
        "--draw",
        "summ",
        "--nbeds-icu",
        "0.1",
        "--inn-infec",
        "10",
        "--p-house",
        "0.4",
    ]
    assert main(argv) == 0
    assert (tmp_path / "output" / "yoyo-lockdown-summary.png").exists()


def test_command_line_values_override_the_scenario():
    args = build_parser().parse_args(["run", "-s", "-1", "--p-work", "0.3", "--immunity-days", "30", "60"])
    from pandemic_simulation.cli import _prepare

    _, config, _ = _prepare(args)
    assert config.rates.work == 0.3
    assert config.rates.store == 0.2  # from the scenario
    assert tuple(config.disease.immunity_days) == (30, 60)


def test_sweep_scenario(tmp_path):
    assert main(["run", *SMALL, "-s", "10", "-p", "-1", "H", "true", "--variants", "2", "--draw", "variants"]) == 0
    assert (tmp_path / "output" / "variants-variants.png").exists()


def test_sweeps_cannot_be_saved_as_daily_series(caplog):
    assert main(["run", *SMALL, "-s", "10", "-p", "-1", "H", "true", "--variants", "2", "--save", "x.npz"]) == 2
    assert "--save only supports daily series" in caplog.text


@pytest.mark.parametrize(
    ("argv", "message"),
    [
        (["run", "-s", "99"], "unknown scenario 99"),
        (["run", "-s", "1"], "takes 1 parameter"),
        (["run", *SMALL, "--p-house", "2"], "house must be a probability"),
        (["run", *SMALL, "--draw", "nope"], "unknown or ambiguous chart"),
        (["animate", *SMALL, "-s", "10", "-p", "-1", "C", "false"], "cannot be animated"),
    ],
)
def test_user_errors_exit_with_status_2_and_a_message(argv, message, caplog):
    assert main(argv) == 2
    assert message in caplog.text


def test_abbreviated_options_are_refused():
    with pytest.raises(SystemExit):
        main(["run", "--imm", "30", "60"])


def test_rate_flags_are_ignored_with_a_warning_when_the_scenario_owns_the_rates(caplog):
    assert main(["run", *SMALL, "-s", "7", "-p", "false", "--p-work", "0.5"]) == 0
    assert "sets contact rates itself" in caplog.text


def test_list_shows_every_scenario_and_its_parameters(capsys):
    assert main(["list"]) == 0
    out = capsys.readouterr().out
    assert "just-a-flu" in out
    assert "variant_kind {C, I, M, H, MH, HM}" in out


def test_benchmark_reports_each_step(capsys):
    assert main(["benchmark", *SMALL]) == 0
    out = capsys.readouterr().out
    assert "built in" in out
    assert "transport" in out


def test_animate_writes_a_gif(tmp_path):
    assert main(["-q", "animate", "--individuals", "200", "--days", "4", "-s", "-1", "-o", "anim.gif"]) == 0
    from PIL import Image

    with Image.open(tmp_path / "anim.gif") as gif:
        assert gif.n_frames == 4


def test_show_option_displays_charts(monkeypatch):
    import matplotlib.pyplot as plt

    shown = []
    monkeypatch.setattr(plt, "show", lambda: shown.append(1))
    assert main(["run", *SMALL, "--draw", "new", "--show"]) == 0
    assert shown == [1]


def test_seed_makes_the_command_line_reproducible(tmp_path):
    for name in ("a", "b"):
        assert main(["-q", "run", *SMALL, "-s", "-1", "--seed", "11", "--save", f"{name}.npz"]) == 0
    a, b = (EnsembleResult.load(tmp_path / f"{n}.npz") for n in ("a", "b"))
    np.testing.assert_array_equal(a["dead"], b["dead"])


def test_module_entry_point_runs():
    import subprocess
    import sys

    completed = subprocess.run(
        [sys.executable, "-m", "pandemic_simulation", "--version"], capture_output=True, text=True
    )
    assert completed.returncode == 0
    assert completed.stdout.startswith("pandemic-sim ")
