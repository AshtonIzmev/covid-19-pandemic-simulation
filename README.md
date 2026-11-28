[![CI](https://github.com/AshtonIzmev/covid-19-pandemic-simulation/actions/workflows/ci.yml/badge.svg)](https://github.com/AshtonIzmev/covid-19-pandemic-simulation/actions/workflows/ci.yml)
[![codecov](https://codecov.io/gh/AshtonIzmev/covid-19-pandemic-simulation/branch/master/graph/badge.svg)](https://codecov.io/gh/AshtonIzmev/covid-19-pandemic-simulation)
[![pypi](https://badge.fury.io/py/pandemic-simulation.svg)](https://badge.fury.io/py/pandemic-simulation)
[![license](https://img.shields.io/pypi/l/pandemic-simulation.svg)](https://github.com/AshtonIzmev/covid-19-pandemic-simulation/blob/master/LICENSE)

# pandemic-simulation

An agent-based epidemic simulator. Instead of solving the differential
equations of a [SEIR model](https://en.wikipedia.org/wiki/Compartmental_models_in_epidemiology#The_SEIR_model),
it generates a synthetic town (households, workplaces, grocery stores, public
transport) and simulates every inhabitant, day by day. It records who infected
whom and where, so reproduction numbers and generation intervals are measured,
not assumed. Use it to compare lockdown, isolation, vaccination and variant
scenarios.

![An unmitigated epidemic spreading through a town of 1,500 people](images/spread.gif)

## Quick start

```bash
pip install pandemic-simulation        # Python 3.11+

pandemic-sim list                      # the scenario catalogue
pandemic-sim run -s -1 --individuals 5000 --runs 10 --draw summary
```

```
scenario -1 (just-a-flu): 10 runs of 180 days, 5000 individuals
simulated in 1.48 s
Outcome                               mean   95% of runs
Infections per inhabitant            0.998   [0.997, 0.999]
Deaths                                 117   [97, 139]
Deaths per inhabitant               0.0234   [0.0193, 0.0279]
Peak hospitalised                       94   [79, 109]
Day of the epidemic peak                33   [29, 35]
Days with ICU saturated                 40   [36, 42]
Initial reproduction number           4.28   [3.84, 4.74]
Generation interval (days)            5.42   [5.36, 5.5]
wrote output/just-a-flu-summary.png
```

Runs are spread over CPUs with `--workers N` (`-1` for all but one), and
every result is reproducible from `--seed`.

## What is simulated

* **The town.** Household sizes and ages follow Moroccan census data. The
  first two members of a household are adults, and every adult works in a
  micro, small or large company. Each household shops at its nearest stores.
  Commuters cross the city grid and meet the people whose commute crosses
  theirs.
* **The disease.** When someone is infected, their age determines how likely
  the infection is to be symptomatic and to need hospital care
  ([Davies et al. 2020](https://doi.org/10.1038/s41591-020-0962-9),
  [Verity et al. 2020](https://doi.org/10.1016/S1473-3099(20)30243-7)).
  Hospital deaths reproduce the published infection fatality ratios as long
  as intensive care copes, and rise once it is saturated. The course of each
  infection follows individual delays: latent and presymptomatic periods,
  admission, hospital stay, recovery and immunity. Asymptomatic cases transmit
  less. Symptomatic cases may self-isolate at onset, and a hospitalisation
  sends the household into isolation.
* **A day.** People meet at home every day. On working days they also meet
  at work and on public transport, and at weekends in grocery stores. Every
  infection is attributed to an infector and a place.

The specification, with sources, the transmission formula, the estimators and
the model's limitations, is in [docs/MODEL.md](docs/MODEL.md).

## Scenarios

| Id | Scenario | Parameters (`-p`) |
|---|---|---|
| −1 | No restrictions | |
| 0 | Strict lockdown, never lifted | |
| 1 | Loosen after N days without a case | `quiet_days` |
| 2 | Yo-yo: loosen when quiet, tighten when hospitals fill up | `quiet_days bed_factor max_strength` |
| 3 | Light restrictions eroding every week | `weekly_increase` |
| 4 | Contagious people turning rogue | `rogues_per_day factor` |
| 5 | Non-compliant neighbourhoods | `n_blocks factor` |
| 6 | Imported cases | `imported_per_day` |
| 7 | Progressive unlock, optional relock | `relock` |
| 8 | Progressive unlock plus volunteer infection | `max_age` |
| 9 | Elderly-first vaccination | `daily_vaccination_rate` |
| 10 | Variant sweep | `daily_vaccination_rate variant_kind restrict_genetic_cost` |

## Experiments

Every configuration field can be set, swept and calibrated. From lowest to
highest precedence: library defaults, the scenario's settings, an
experiment file, `--set PATH=VALUE`, then dedicated options such as
`--individuals`.

**Calibrate** transmissibility to a published R0. This one finds the factor
that gives R0 = 2.5:

```bash
pandemic-sim calibrate -s -1 --individuals 10000 --days 60 --initial-infections 20 --runs 8 --target 2.5
```

```
transmission factor: 0.3536
initial R: 2.529 [2.433, 2.676] over 8 runs (target 2.5)
use: --p-house 0.1768 --p-work 0.03536 --p-store 0.07071 --p-transport 0.03536
```

**Record experiments** in TOML files. [`experiments/r0-2.5.toml`](experiments/r0-2.5.toml)
stores the calibration above:

```bash
pandemic-sim run -s -1 --config experiments/r0-2.5.toml --runs 20 --summary results.json
```

`--summary` writes every outcome, with its mean and 95% range, together with
the full configuration, scenario parameters, seed and package version needed
to reproduce it.

**Sweep** any parameter. How much does self-isolation of symptomatic cases
protect a town at R0 = 2.5?

```bash
pandemic-sim sweep -s -1 --config experiments/r0-2.5.toml --individuals 5000 --param disease.isolation_compliance --values 0 0.25 0.5 0.75 1 --runs 24 --outcome attack_rate
```

```
disease.isolation_compliance   Infections per inhabitant   95% of runs
0                                               0.97   [0.964, 0.978]
0.25                                           0.953   [0.942, 0.959]
0.5                                            0.927   [0.914, 0.937]
0.75                                           0.887   [0.873, 0.902]
1                                               0.82   [0.795, 0.847]
```

![Infections against isolation compliance](images/isolation-sweep.png)

Even perfect compliance spares fewer than one inhabitant in five. About half
of infections are asymptomatic, and the others transmit for a day or two
before symptoms appear. Every value of the sweep reuses the same random
seeds, so the differences come from the parameter, not from noise.

## Examples

**An unmitigated epidemic.** Almost everyone is infected within two months,
and about 2.3% of the town dies. Intensive care is saturated for 40 days.

```bash
pandemic-sim run -s -1 --individuals 5000 --runs 10 --draw population new reproduction places
```

![Population by health status](images/population.png)
![New cases per day](images/new-cases.png)

**Reproduction number and places of infection, measured on the transmission
tree.** Each day's infections cause about four new ones at first. The number
falls below 1 as susceptible people run out. Two thirds of infections happen
at home.

![Reproduction number](images/reproduction.png)
![Where infections happen](images/places.png)

**Short immunity brings a second wave.** At R0 = 2.5 with immunity lasting 60
to 90 days, a second wave starts as soon as protection wanes. The virus then
dies out in the trough that follows.

```bash
pandemic-sim run -s -1 --config experiments/r0-2.5.toml --individuals 5000 --days 600 --immunity-days 60 90 --seed 3 --draw population
```

![Waves under short immunity](images/waves.png)

**Many runs, one scenario.** Individual runs of a strict lockdown, from the
mildest to the deadliest: the same policy ends with anything from a handful
of cases to a tenth of the town infected.

```bash
pandemic-sim run -s 0 --individuals 3000 --days 200 --runs 30 --draw examples
```

![Individual runs](images/examples.png)

## Python API

```python
from pandemic_simulation import get_scenario, run_scenario

# Required with workers != 1: macOS and Windows start worker processes by
# re-importing this script.
if __name__ == "__main__":
    scenario = get_scenario(2)  # yo-yo lockdown
    config = scenario.configure({"population.n_individuals": 10_000, "rates.house": 0.3})
    params = scenario.parse_parameters(["7", "1", "2"])

    result = run_scenario(scenario, config, params, n_runs=20, seed=1, workers=-1)
    result.mean("hospitalized")  # daily mean over runs
    result.summary()["deaths"]  # Estimate(mean=..., low=..., high=..., n=20)
    result.save("yoyo.npz")  # every daily series, outcome and the provenance
```

`simulate(..., record_transmissions=True)` returns the full transmission
log of a run. Custom interventions subclass `Policy` and act on the
simulation through `before_day` and `after_day` hooks. See
[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md#adding-a-scenario).

## Validation and performance

The test suite checks the model against analytic and published
expectations, not just its mechanics:

* exposures combine as `1 − ∏(1 − pᵢ)`;
* hospitalisations and deaths by age reproduce Verity et al.;
* infections are attributed in proportion to their hazard;
* the reproduction number equals the mean offspring of each cohort;
* the emergent generation interval matches published estimates;
* calibration reaches its target;
* the epidemic responds in the expected direction to contact rates,
  intensive care capacity, vaccination and variants.

See [docs/MODEL.md](docs/MODEL.md#validation).

A town of 35,000 people builds in about 1.5 s. A 180-day run takes 0.3 s
under lockdown and about 1 s for an unmitigated epidemic, on one core
(`pandemic-sim benchmark`).

## Development

```bash
make install   # editable install with dev tools and pre-commit hooks
make check     # ruff, mypy --strict, pytest with coverage (as in CI)
```

See [CONTRIBUTING.md](CONTRIBUTING.md) and [CHANGELOG.md](CHANGELOG.md).
Version 1.0 rebuilt the disease model on published data and fixed model bugs
that affected every published figure. The changelog explains what changed.

## Articles

The approach and the first results are explained (in French) in:

* [Simulation de la pandémie](https://issam.ma/jekyll/update/2020/04/11/covid-pandemic-simulation.html)
* [Scénarios de déconfinement](https://issam.ma/jekyll/update/2020/05/01/pandemic-lockdown-scenarios.html)
* [Immunité macro-économique](https://issam.ma/jekyll/update/2020/07/04/macro-economic-immunity.html)
* [Mutation et mortalité](https://issam.ma/jekyll/update/2021/03/10/mutation-mortalite.html)

They were written with versions 0.x. That version's population had almost no
one over 60, and its clinical rates were not those used now, so its figures
are not comparable with this version's.
