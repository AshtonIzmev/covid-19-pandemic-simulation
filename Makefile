PYTHON ?= python

.PHONY: install lint format typecheck test coverage check build clean

install:  ## editable install with development tools
	$(PYTHON) -m pip install -e ".[dev]"
	pre-commit install

lint:
	$(PYTHON) -m ruff check .
	$(PYTHON) -m ruff format --check .

format:
	$(PYTHON) -m ruff check . --fix
	$(PYTHON) -m ruff format .

typecheck:
	$(PYTHON) -m mypy

test:
	$(PYTHON) -m pytest

coverage:
	$(PYTHON) -m pytest --cov --cov-report=term --cov-report=xml

check: lint typecheck coverage  ## everything CI runs

build:
	$(PYTHON) -m build
	$(PYTHON) -m twine check --strict dist/*

clean:
	rm -rf build dist src/*.egg-info .pytest_cache .mypy_cache .ruff_cache .hypothesis .coverage coverage.xml output
	find . -name __pycache__ -type d -prune -exec rm -rf {} +
