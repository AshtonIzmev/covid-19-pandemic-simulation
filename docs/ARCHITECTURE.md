# Architecture

```
cli.py ──▶ calibration.py ──▶ runner.py ──▶ engine.py ──▶ dynamics.py
  │            scenarios.py ──▶    │             │              │
  │                │               ▼             ▼              ▼
  │                ▼          population.py   state.py      _arrays.py
  │           policies.py          │          (transmission log)
  ▼                                ▼
plotting.py / animation.py    demographics.py (reference data)
  ▲
  └── results.py ◀── analysis.py (estimators, outcomes)   (all configured by config.py)
```

| Module | Responsibility |
|---|---|
| `config.py` | Frozen, validated dataclasses; `with_overrides`, TOML experiment files, `PATH=VALUE` parsing |
| `demographics.py` | Reference data (age pyramid, clinical ratios) and vectorised samplers |
| `population.py` | Builds the immutable `Population` (households, work, stores, commuting graph) |
| `state.py` | `Status`, the mutable per-run `EpidemicState` and its transmission log |
| `dynamics.py` | One day of transmission (with infector attribution) and natural history, vectorised |
| `analysis.py` | Reproduction numbers, generation interval, per-run outcomes and their estimates |
| `engine.py` | The day loop, `Policy` hooks and `DayContext` |
| `policies.py` | Reusable interventions |
| `scenarios.py` | The catalogue: settings, parameters and policy factory per scenario |
| `runner.py` | Ensembles and sweeps over any field, serial or in a process pool; provenance |
| `calibration.py` | Transmissibility factor for a target R0 |
| `results.py` | `RunResult`, `EnsembleResult` (save/load), `SweepResult` |
| `plotting.py`, `animation.py` | Pure functions from results to figures |
| `cli.py` | Argument parsing and the six commands |

## Design decisions

**Arrays, not objects.** Individuals are rows in numpy arrays and every rule
is a vectorised operation, so the cost of a day grows with the number of
*contacts with contagious people*, not with Python loops over the whole
population. Relations (house → members, workplace → staff, commuter →
contacts) use compressed sparse rows. An earlier attempt at numpy arrays
(see the 0.x backlog) failed because it vectorised data structures but kept
per-individual control flow; here, control flow is vectorised too.

**One engine, many policies.** The 0.x code had one module per scenario,
each repeating the day loop with small edits; a bug fixed in one copy stayed
in the others. Scenarios are now declarative (`Scenario`: settings,
parameters, policy factory) and their behaviour lives in small `Policy`
classes with `before_day` / `after_day` hooks. A policy instance holds the
state of one run and is created fresh for every run.

**Immutable inputs, explicit state.** Configurations and the population are
frozen; everything a run mutates lives in its `EpidemicState` (including a
private copy of behaviour, which some scenarios alter). Runs cannot leak
into each other, and the population can be shared across processes.

**Layered configuration.** Library defaults < scenario settings < experiment
file < `--set` < dedicated options, merged in one `with_overrides` call, so
validation sees the final values. Command-line flags used to be silently
overwritten by scenario code.

**Measure, don't assume.** Every infection is attributed to an infector,
which turns each run into a transmission tree. Reproduction numbers,
generation intervals and infections by place are computed from that tree,
exactly, rather than estimated from case counts. The attribution costs one
extra sort per day.

**Results carry their provenance.** Saved results and JSON summaries embed
the full configuration, scenario parameters, seed and package version, so
any figure can be reproduced from its file.

**Reproducibility by construction.** One integer seed is expanded with
`numpy.random.SeedSequence` into a population stream and one stream per run
(and per variant). Results are identical whatever the number of workers or
the order in which runs finish, and adding runs does not change the
existing ones. Both properties are tested.

**Standard library parallelism.** Runs are independent, so a
`ProcessPoolExecutor` whose initializer ships the population once per worker
is enough. It replaced Ray, which was the heaviest dependency of 0.x and
slower to start than a whole small simulation.

**Minimal dependencies.** numpy and matplotlib only (Pillow, which writes
GIFs, comes with matplotlib). pandas, scipy, scikit-learn, Ray, joblib,
psutil and tqdm were replaced by a few lines of numpy each.

## Performance

35,000 individuals, 180 days, one core (`pandemic-sim benchmark`):

| | 0.3.0 | 1.0.0 |
|---|---|---|
| Build the town | 12.6 s | 1.5 s |
| Lockdown run (scenario 0) | 6.1 s | 0.3 s |
| Unmitigated epidemic (scenario −1) | ≥ 6 s, grows with spread | about 1 s |

In an unmitigated epidemic, half of the time is spent in commuting contacts,
which is where any further optimisation should start.

## Adding a scenario

1. If no existing policy fits, subclass `Policy` in `policies.py`. Keep
   per-run state in fields with `init=False`, and record extra daily series
   with `ctx.record(name, value)`.
2. Register a `Scenario` in `scenarios.py` with its settings (dotted paths),
   its `Parameter`s and a `make_policy` factory.
3. Add its parameters to `EXAMPLE_PARAMS` in `tests/test_scenarios.py`, unit
   tests for the policy in `tests/test_policies.py`, and, if it makes a
   claim about outcomes, a check in `tests/test_validation.py`.

Scenario variations that only change parameters do not need code: write an
experiment file in `experiments/` (they are validated by the test suite).
