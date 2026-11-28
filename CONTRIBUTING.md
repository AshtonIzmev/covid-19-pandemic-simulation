# Contributing

```bash
python -m venv .venv && source .venv/bin/activate
make install   # editable install, dev tools, pre-commit hooks
make check     # lint, strict type check and tests with coverage, exactly as CI
```

* Every change to the model comes with a test that would have failed
  before it. Changes that alter simulated outcomes are listed under
  "Results that change" in `CHANGELOG.md`.
* Model behaviour is specified in [`docs/MODEL.md`](docs/MODEL.md); update it
  in the same change as the code.
* Coverage must stay above 95% (branch coverage) and `mypy --strict` clean.
* Releases: bump `__version__` in `src/pandemic_simulation/__init__.py`,
  update the changelog, then push a `vX.Y.Z` tag. The release workflow
  publishes to PyPI through trusted publishing.
