# Changelog

## 1.0.0 — Typed, vectorised rewrite

The simulator is now the `pandemic_simulation` package: typed frozen
configuration, a vectorised numpy engine, scenarios expressed as policies on
a single day loop, and a `pandemic-sim` command line. See
[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for the design and
[docs/MODEL.md](docs/MODEL.md) for the model specification.

### Results that change

Every published figure was produced by 0.x and **will not reproduce** with
this version. Four model bugs were fixed, in decreasing order of impact:

- **Ages were not drawn from the age pyramid.** The sampler drew a fresh
  random number for every age band it inspected, which strongly favours the
  first bands: 0.2% of adults were 60 or older instead of 17.6%, and the
  mean adult age was 33 instead of 43. Simulated death tolls were too low
  across the board.
- **More contagious contacts made a place safer.** The infection
  probability of a place was `p × product of the infectors' behaviours`;
  with behaviours below 1, a second infector *lowered* the risk. Exposures
  now combine independently: `1 − ∏(1 − pᵢ)`. A single infector gives the
  same probability as before.
- **People working from home caught the virus on public transport.** A
  contagious commuter now meets up to `transport_contact_cap` of their usual
  fellow commuters *among those commuting that day*. Whether a worker
  commutes is decided once per day for both transport and work (it used to
  be two independent draws).
- **Hospitalised patients went shopping.** They no longer do.

Smaller changes:

- All disease delays count from the day of infection. An incubation of `d`
  days used to make people contagious on day `t + d + 1`, one day later than
  the hospitalisation and outcome delays implied.
- Immunity lasts its full configured duration. Recoveries used to lose a
  day, so a one-day immunity gave none.
- Hospitalisation and outcome delays must be at least one day. Shorter
  delays used to mean the event never happened.
- The vaccination campaign immunises the last healthy people when fewer
  remain than the daily quota. It used to stop altogether.
- Variant kind `HM` raises hospitalisation while lowering mortality. It used
  to be a duplicate of `MH`.
- Ages are uniform over a whole five-year band (24, 29, … were never drawn).
- Rogue neighbourhoods pick distinct blocks.
- A worker's commuting contacts no longer include themselves.
- Outside transmission in scenario 3 is capped at probability 1.

**How these were checked.** Before the 0.x code was removed, both engines
ran the same scenarios (5,000 individuals, 150 days, 12 runs). With the old
combination rule and the old age sampler temporarily re-introduced, the new
engine reproduced 0.3.0 (scenario −1: 139 ± 15 deaths vs 149 ± 15;
scenario 9: 45 ± 7 vs 46 ± 7), and the remaining differences came from the
transport fix. With every fix of this release, scenario −1 kills 212 ± 13
people and scenario 9 kills 90 ± 13 (0.3.0: 149 ± 15 and 46 ± 7).

### Breaking changes

- Python 3.11 or newer.
- One entry point, `pandemic-sim` (or `python -m pandemic_simulation`), with
  `run`, `list`, `animate` and `benchmark` commands. The `simulator` and
  `scenario` top-level packages, which shadowed generic names in every
  installation, are gone.
- Options have readable names; the 0.x spellings remain as aliases:

  | 0.x | 1.0 |
  |---|---|
  | `python -m scenario.run --sce 2 --extra 7 1 2` | `pandemic-sim run -s 2 -p 7 1 2` |
  | `python -m simulator.run` | `pandemic-sim run` (scenario 0 by default) |
  | `--nind`, `--nday`, `--nrun`, `--ncpu` | `--individuals`, `--days`, `--runs`, `--workers` |
  | `--death-bounds` | `--outcome-days` |
  | `--show-plot` | `--show` |
  | `--draw exa pop summ R0 R0d metasimu` | same names, or `examples population summary r-sliding r-daily variants` |

  Abbreviated options (`--imm` for `--immunity-bounds`) are no longer
  accepted: they break whenever a new option shares their prefix.
- Explicit options now override scenario settings instead of being silently
  overwritten. Scenarios 7 and 8 set contact rates themselves and warn that
  rate options are ignored.
- Scenario parameters are checked by name, type and count, and
  `pandemic-sim list` documents them.
- Charts are written to `./output` (`--output-dir`) with stable names
  (`<scenario>-<chart>.png`) instead of timestamped files in
  `images/output`. `run --save results.npz` stores every daily series.
- The "examples" chart shows runs spread across the range of death tolls
  instead of k-means cluster centres.
- `animate` renders a real run on the town map; 0.x animated a hard-coded
  ten-person example.
- The environment cache (`env_models/`) is gone: building a town is now
  faster than loading it was. The old cache also ignored the seed.

### Performance

35,000 individuals, 180 days, one core: town built in 1.5 s instead of
12.6 s, a lockdown run in 0.3 s instead of 6.1 s, an unmitigated epidemic in
0.9 s. Runtime dependencies drop from nine to two (numpy, matplotlib);
Ray is replaced by the standard library's process pool.

### Quality

- 248 tests, 99% branch coverage, enforced at 95% in CI, including
  statistical validation of the model against analytic expectations
  (`tests/test_validation.py`) and property-based tests of the array
  helpers.
- `mypy --strict`, ruff lint and format, pre-commit hooks.
- CI on Linux (Python 3.11–3.13), macOS and Windows; the built wheel is
  installed and exercised outside the source tree; tagged releases publish
  to PyPI through trusted publishing.

## 0.3.0 — Modernisation

The project had not been touched since 2021 and no longer ran on a current
Python. This release brings it back to life, fixes the bugs that surfaced along
the way, and grows the test suite from "does it import" to "does it simulate
what it claims to".

### Results that change

Three fixes change simulation output. Anything published from scenarios 7, 8
or 10 will not reproduce exactly against this version.

- **Scenarios 7 and 8 — lockdown interpolation.** The six lockdown parameters
  were computed as `confined * u + (normal - confined) * u`, which simplifies to
  `normal * u`. With the lockdown fully on (`u = 0`) every infection
  probability was therefore **0**: the epidemic could not start at all until the
  first unlock step, and the confined regime was never actually simulated. Now
  `confined + (normal - confined) * u`, in the shared
  `scenario.helper.scenario.apply_unlock_progress`.
- **Scenario 10 — compounding genetic cost.** The four variant factors were
  initialised once outside the sweep and divided in place on every iteration, so
  under `restrict_genetic_cost` each step re-normalised the previous step's
  already-normalised values and all four decayed toward zero. They are now
  derived per variant by `get_variant_factors`.
- **Scenario 7 — `--extra` flag parsing.** The relock switch was read as
  `bool(value)` on an argparse string, so `--extra 0` turned relocking *on*.
  Booleans now go through `parse_bool`.

### Fixed

- `random.sample()` has rejected sets and dict views since Python 3.11, which
  made the environment builder — and therefore every entry point — fail
  immediately on any modern interpreter.
- Every plot raised `ZeroDivisionError` when a run was shorter than the tick
  count (`--nday 8`), and its x labels drifted away from the tick positions
  whenever `nday` was not a multiple of `x_tick`. Both are handled by the new
  `set_day_xticks`.
- `plt.savefig` assumed `images/output` existed; the directory is now created on
  demand, figures are closed after saving, and the location is configurable via
  `PANDEMIC_SIMULATION_OUTPUT_DIR`.
- `--draw R0d` also drew the sliding-R0 graph, and `--draw metasimu` was
  unreachable because it hung off an `elif` on the R0 branch. `--draw` now
  resolves each token to exactly one graph and rejects unknown names.
- `--ncpu -N` computed `cpu_count - (-N)`, asking ray for more cores than the
  machine has rather than leaving N free.
- Scenario 5 sent one extra progress tick per run, overshooting its own bar.
- Single-run plots showed no error bars: `scipy.stats.sem` returns `nan` for one
  sample. `sem_or_zero` returns zeros instead.
- `IDEA_K` (per-individual mortality rate) and `DEA_K` (countdown to the
  death roll) were the same string, `"individual_to_death_mapping"`.
- `animate_base_lockdown` accumulated its history in module-level lists and
  appended the live state dict by reference, so every day of the replay was a
  copy of the last one.
- `simulator/animation.py` built its figure and called `plt.show()` at import
  time, and `init_plot` passed an empty list where matplotlib wants an
  `(N, 2)` array.
- `python -m simulator.run` printed raw profiling arrays; profiling is now
  opt-in and belongs to `python -m simulator.run_benchmark`.
- `--scenario-id`'s help text read "Immunity bounds".
- `get_virus_simulation_t0` drew four sets of four periods per individual and
  kept one value from each, burning 12 random numbers out of every 16.

### Changed

- Packaging moved from `setup.py` to `pyproject.toml`. The declared
  dependencies were wrong: `sklearn` (the dead shim) instead of
  `scikit-learn`, `argparse` (stdlib since 2.7), `seaborn` (never imported),
  and no `ray`, `joblib`, `tqdm` or `psutil` despite all four being required.
- Travis CI replaced by GitHub Actions, testing 3.9 / 3.11 / 3.13.
- `ruff` added and the tree made clean under it; wildcard imports replaced by
  explicit ones throughout.
- Argument parsing extracted to `parser.parse_params`, shared by the three
  entry points, each of which now exposes a testable `main(argv)`.
- `--extra-scenario-params` is read through a typed `read_extra_params` that
  names what the scenario expected instead of raising `IndexError` later.
- Dead code removed: `build_2d_item_behavior`, `get_store_index`, `flatten`,
  and the unused `QUARANTINE_DAYS` parameter.

### Tests

- 305 tests, 99% coverage (was 63%).
- The scenario tests previously called `do_parallel_run.remote(...)` and
  asserted `len(stats_l) > 0`. A ray future only raises when awaited, so a
  scenario could fail on every single day and the test still passed. Every run
  now goes through `ray.get`, and the statistics are checked against model
  invariants: population conservation, monotone death toll, contagious ⊆
  infected, reproducibility under a fixed seed and environment.
- Assertions on exact RNG draws — which is what broke on the scipy upgrade —
  replaced by property and distribution assertions.
- New coverage for the argument parser, the statistics layer, the plot
  dispatch, the three CLI entry points, and the environment-model cache.
