"""The command line, driven exactly as a user would."""

import json

import numpy as np
import pytest

from pandemic_simulation import EnsembleResult
from pandemic_simulation.cli import build_parser, main

SMALL = ["--individuals", "300", "--days", "15"]


@pytest.fixture(autouse=True)
def _in_tmp(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)


def test_run_prints_outcomes_draws_and_saves(tmp_path, capsys):
    code = main(["run", *SMALL, "-s", "-1", "-n", "3", "--draw", "pop", "new", "--save", "out.npz"])
    assert code == 0
    assert sorted(p.name for p in (tmp_path / "output").iterdir()) == [
        "just-a-flu-new.png",
        "just-a-flu-population.png",
    ]
    loaded = EnsembleResult.load(tmp_path / "out.npz")
    assert loaded.n_runs == 3
    assert loaded.outcomes["deaths"].shape == (3,)
    out = capsys.readouterr().out
    assert "Initial reproduction number" in out
    assert "95% of runs" in out


def test_summary_json_records_outcomes_and_provenance(tmp_path):
    assert main(["-q", "run", *SMALL, "-n", "2", "--seed", "5", "--summary", "s.json"]) == 0
    summary = json.loads((tmp_path / "s.json").read_text())
    assert summary["runs"] == 2
    assert set(summary["outcomes"]["deaths"]) == {"mean", "low", "high", "n"}
    assert summary["provenance"]["seed"] == 5
    assert summary["provenance"]["config"]["population"]["n_individuals"] == 300


def test_configuration_layers(tmp_path):
    (tmp_path / "exp.toml").write_text("[rates]\nhouse = 0.2\nwork = 0.3\n[disease]\nlatent_days = [2, 3]\n")
    args = build_parser().parse_args(
        [
            "run",
            "-s",
            "-1",
            "--config",
            "exp.toml",
            "--set",
            "rates.work=0.4",
            "--set",
            "rates.store=0.5",
            "--p-store",
            "0.6",
        ]
    )
    from pandemic_simulation.cli import _prepare

    _, config, _ = _prepare(args)
    assert config.rates.house == 0.2  # file over scenario
    assert config.rates.work == 0.4  # --set over file
    assert config.rates.store == 0.6  # dedicated option over --set
    assert tuple(config.disease.latent_days) == (2, 3)


def test_sweep_command(tmp_path, capsys):
    argv = ["sweep", *SMALL, "-n", "2", "--param", "rates.house", "--values", "0.1", "0.5", "--outcome", "attack_rate"]
    assert main(argv) == 0
    out = capsys.readouterr().out
    assert out.splitlines()[0].startswith("rates.house")
    assert len(out.splitlines()) == 3
    assert (tmp_path / "output" / "lockdown-sweep-attack_rate.png").exists()


def test_sweep_rejects_unknown_or_structured_fields(caplog):
    assert main(["sweep", *SMALL, "--param", "rates.nope", "--values", "1"]) == 2
    assert "not a configuration field" in caplog.text
    assert main(["sweep", *SMALL, "--param", "disease.latent_days", "--values", "1"]) == 2
    assert "not a numeric field" in caplog.text


def test_calibrate_command(capsys):
    argv = ["calibrate", "-s", "-1", "--individuals", "2000", "--days", "90", "--initial-infections", "10", "-n", "3"]
    assert main([*argv, "--target", "2"]) == 0
    out = capsys.readouterr().out
    assert "transmission factor" in out
    assert "--p-house" in out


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
        "--contagion-bounds",
        "3",
        "5",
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
    assert (tmp_path / "output" / "variants-sweep-deaths.png").exists()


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


def test_sweeping_rates_of_a_scenario_that_sets_them_is_refused(caplog):
    argv = ["sweep", *SMALL, "-s", "7", "-p", "false", "--param", "rates.house", "--values", "0.1", "0.9"]
    assert main(argv) == 2
    assert "would have no effect" in caplog.text


def test_whole_number_fields_reject_fractions(caplog):
    assert main(["sweep", *SMALL, "--param", "population.n_individuals", "--values", "300.5"]) == 2
    assert "whole numbers" in caplog.text
