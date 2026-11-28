"""The documentation must keep working: its examples are executed here."""

import re
import shlex
from pathlib import Path

import pytest

from pandemic_simulation.cli import build_parser

ROOT = Path(__file__).resolve().parents[1]
README = (ROOT / "README.md").read_text(encoding="utf-8")


def code_blocks(language: str) -> list[str]:
    return re.findall(rf"```{language}\n(.*?)```", README, flags=re.DOTALL)


def test_readme_python_example_runs(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    [example] = code_blocks("python")
    exec(compile(example, "README.md", "exec"), {"__name__": "__main__"})
    assert (tmp_path / "yoyo.npz").exists()


@pytest.mark.parametrize(
    "command",
    [line for block in code_blocks("bash") for line in block.splitlines() if line.startswith("pandemic-sim ")],
)
def test_readme_commands_parse(command):
    args = shlex.split(command.split("#")[0])[1:]
    build_parser().parse_args(args)  # raises SystemExit on an unknown or malformed option
