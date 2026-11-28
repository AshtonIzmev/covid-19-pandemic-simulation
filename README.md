[![CI](https://github.com/AshtonIzmev/covid-19-pandemic-simulation/actions/workflows/ci.yml/badge.svg)](https://github.com/AshtonIzmev/covid-19-pandemic-simulation/actions/workflows/ci.yml)
[![codecov](https://codecov.io/gh/AshtonIzmev/covid-19-pandemic-simulation/branch/master/graph/badge.svg)](https://codecov.io/gh/AshtonIzmev/covid-19-pandemic-simulation)
[![pypi](https://badge.fury.io/py/pandemic-simulation.svg)](https://badge.fury.io/py/pandemic-simulation)
[![license](https://img.shields.io/pypi/l/pandemic-simulation.svg)](https://github.com/AshtonIzmev/covid-19-pandemic-simulation/blob/master/LICENSE)

# pandemic-simulation

An agent-based epidemic simulator. Instead of solving the differential
equations of a [SEIR model](https://en.wikipedia.org/wiki/Compartmental_models_in_epidemiology#The_SEIR_model),
it generates a synthetic town (households, workplaces, grocery stores, public
transport) and simulates every inhabitant, day by day, to compare lockdown,
vaccination and variant scenarios.

![An unmitigated epidemic spreading through a town of 1,500 people](images/spread.gif)

## Quick start

```bash
pip install pandemic-simulation        # Python 3.11+

pandemic-sim list                      # the scenario catalogue
pandemic-sim run -s -1 --individuals 5000 --runs 10 --draw summary
```

```
scenario -1 (just-a-flu): 10 runs of 180 days, 5000 individuals
simulated in 1.51 s
deaths: 217.5 ± 3.5 (4.35% of the population), peak hospitalised: 81.4, carriers on the last day: 0.0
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
* **The disease.** Each person has their own incubation period,
  hospitalisation day, outcome day and length of immunity. Age-specific rates
  set their chances of self-isolating, being hospitalised and dying. Once
  intensive care is saturated, hospital deaths rise. Hospitalisation sends
  the household into isolation.
* **A day.** People meet at home every day. On working days they also meet
  at work and on public transport, and at weekends in grocery stores.
  Lockdown compliance varies between individuals.

The full specification, with sources, the transmission formula and the
model's limitations, is in [docs/MODEL.md](docs/MODEL.md).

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

Every option of the town, the disease and the contact rates can be
overridden from the command line (`pandemic-sim run --help`). Explicit options
take precedence over a scenario's own settings.

## Examples

**An unmitigated epidemic and its daily new cases.** Almost everyone is
infected within two months, and about 4% of the town dies. Intensive care
capacity is exceeded many times over, which drives that death toll.

```bash
pandemic-sim run -s -1 --individuals 5000 --runs 10 --draw population new
```

![Population by health status](images/population.png)
![New cases per day](images/new-cases.png)

**Short immunity and a lockdown produce waves.** With immunity lasting 60 to
90 days, a lockdown slows the virus down enough that it is still circulating
when the first people lose their protection. Wave follows wave, and deaths
keep climbing. Without a lockdown (scenario −1), the same virus burns
through the town once and disappears.

```bash
pandemic-sim run -s 0 --individuals 5000 --days 500 --immunity-days 60 90 --draw population
```

![Waves under short immunity](images/waves.png)

**Many runs, one scenario.** Individual runs of the same scenario, from the
mildest to the deadliest.

```bash
pandemic-sim run -s 0 --individuals 3000 --days 200 --runs 30 --draw examples
```

![Individual runs](images/examples.png)

**Virus variants.** Death toll as a function of a variant's mortality factor,
under an elderly-first vaccination campaign. The toll stops growing beyond a
factor of about 0.75. A deadlier variant also kills faster, which cuts the
contagious period short and slows the spread.

```bash
pandemic-sim run -s 10 -p -1 M false --individuals 5000 --days 200 --runs 10 --variants 6 --draw variants
```

![Deaths by variant](images/variants.png)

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
    result.final("dead")  # death toll of each run
    result.save("yoyo.npz")
```

Custom interventions subclass `Policy` and act on the simulation through
`before_day` and `after_day` hooks. See
[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md#adding-a-scenario).

## Validation and performance

The test suite checks the simulator against analytic expectations, not just
its mechanics. Combined exposures follow `1 − ∏(1 − pᵢ)`, and deaths by age
reproduce the input fatality table. Every infection is counted exactly once.
The epidemic responds in the expected direction to contact rates, ICU
capacity, vaccination and variants. Results do not depend on the number of
worker processes.

A town of 35,000 people builds in about 1.5 s. A 180-day run takes 0.3 s
under lockdown and 0.9 s for an unmitigated epidemic, on one core
(`pandemic-sim benchmark`).

## Development

```bash
make install   # editable install with dev tools and pre-commit hooks
make check     # ruff, mypy --strict, pytest with coverage (as in CI)
```

See [CONTRIBUTING.md](CONTRIBUTING.md) and [CHANGELOG.md](CHANGELOG.md).
Version 1.0 fixed model bugs that affected every published figure. The
changelog explains what changed and how much.

## Articles

The approach and the first results are explained (in French) in:

* [Simulation de la pandémie](https://issam.ma/jekyll/update/2020/04/11/covid-pandemic-simulation.html)
* [Scénarios de déconfinement](https://issam.ma/jekyll/update/2020/05/01/pandemic-lockdown-scenarios.html)
* [Immunité macro-économique](https://issam.ma/jekyll/update/2020/07/04/macro-economic-immunity.html)
* [Mutation et mortalité](https://issam.ma/jekyll/update/2021/03/10/mutation-mortalite.html)

They were written with versions 0.x, whose population had almost no one
over 60, so their death tolls are underestimated.
