# Model specification

This document is the reference for what the simulator computes. The code
follows it; where they disagree, it is a bug.

## Town

A town of `N` individuals is generated once per seed and shared by every run.

| Element | Rule | Source |
|---|---|---|
| Households | Sizes `floor(X)`, `X ~ Normal(4.52, 4.71)` truncated to `[1, 10]`; mean ≈ 4.1 | Moroccan census figures (HCP) |
| Adults | The first two members of every household (children cannot live alone) | Assumption |
| Ages | Adults from the 20+ bands, other members from the 0–34 bands of the Moroccan pyramid, uniform within a band | [populationpyramid.net, Morocco 2019](https://www.populationpyramid.net/morocco/2019/) |
| Work | Every adult works. Companies are micro (44%, 1–2 staff), small/medium (42%, 3–14) or large (14%, 15–49) | Assumption |
| Places | Houses and stores uniform in the unit square, workplaces concentrated downtown (`4(u − ½)³ + ½`) | Assumption |
| Stores | One per `houses_per_store` houses; each household uses its `store_choices` nearest stores | Assumption |
| Commuting | The square is cut into `grid_blocks²` blocks. A commute walks from the home block to the work block, along y then along x. Each worker mixes in up to `cap` blocks of their walk and meets up to `cap` other commuters in each | Assumption |
| Behaviour | Per individual, `Normal(1, 0.25)` truncated to `[0.5, 1.5]`. Above 1 is riskier: less compliance, closer contact | Assumption |

## Natural history

```
HEALTHY ─▶ INFECTED ─┬─▶ ISOLATED ─────┐
                     └─▶ HOSPITALIZED ─┴─▶ DEAD | IMMUNE ─▶ HEALTHY
```

**Severity is drawn at infection**, from the infected person's age:

* *symptomatic* with the clinical fraction `s(age)`;
* *severe*, among symptomatic cases, with probability `h(age) / s(age)`, so that
  a share `h(age)` of all infections is hospitalised;
* a severe case dies in hospital with probability `f(age) / h(age)`, so that a
  share `f(age)` of all infections is fatal when intensive care copes.

Each individual also draws, once for life, six delays (uniform, in days):

| Delay | Default | Meaning | Source |
|---|---|---|---|
| `latent_days` | 3–6 | infection → infectious | incubation ≈ 5 days ([Lauer et al. 2020](https://doi.org/10.7326/M20-0504)), infectious ≈ 2 days before symptoms ([He et al. 2020](https://doi.org/10.1038/s41591-020-0869-5)) |
| `presymptomatic_days` | 1–3 | infectious → symptom onset | He et al. 2020 |
| `hospitalization_days` | 8–16 | infection → admission (severe cases) | incubation plus onset-to-admission delay |
| `hospital_stay_days` | 5–21 | admission → death or discharge | range of reported medians ([Rees et al. 2020](https://doi.org/10.1186/s12916-020-01726-3)) |
| `recovery_days` | 12–18 | infection → recovery (other cases) | infectious virus rarely found beyond ~10 days after onset ([Wölfel et al. 2020](https://doi.org/10.1038/s41586-020-2196-x)) |
| `immunity_days` | 900–1000 | recovery → susceptible again | assumption (long-lasting) |

Every delay counts from the day of infection: with an infection on day `t`
and a delay of `d` days, the change shows from day `t + d`. Transitions:

* **Infectious**: an `INFECTED` individual transmits once the latent period is
  over. Asymptomatic infections transmit at `subclinical_infectiousness` (0.5)
  times the rate of symptomatic ones ([Davies et al. 2020](https://doi.org/10.1038/s41591-020-0962-9)).
  Isolated and hospitalised patients infect nobody.
* **Self-isolation**: at symptom onset, a symptomatic case isolates with
  probability `isolation_compliance` (0.43, the adherence to self-isolation
  measured in the UK by [Smith et al. 2021](https://doi.org/10.1136/bmj.n608)).
* **Admission**: severe cases are admitted after their admission delay,
  isolated or not. Their infected household members isolate.
* **Hospital outcome**: at the end of the stay the patient dies with
  probability `min(1, f/h × pressure)`, otherwise is discharged immune.
  `pressure = max(1, icu_fraction × hospitalised / ICU beds)`, with
  `icu_fraction` = 0.19 of hospitalised patients needing intensive care
  ([Salje et al. 2020](https://doi.org/10.1126/science.abc3517)) and 0.085 ICU
  beds per 1000 inhabitants (Morocco, 2020). The pressure multiplier is a
  heuristic for care shortage, not a clinical model.
* **Recovery**: cases that are not severe recover after their recovery delay.
* **Waning**: immunity lasts its full duration, then the individual is
  susceptible again and replays the same timeline if reinfected.

### Clinical ratios

By decade of age (the last row covers 80+):

| Age | Fatality `f` (%) | Hospitalised `h` (%) | Symptomatic `s` |
|---|---|---|---|
| 0–9 | 0.00161 | 0.0 | 0.29 |
| 10–19 | 0.00695 | 0.0408 | 0.21 |
| 20–29 | 0.0309 | 1.04 | 0.27 |
| 30–39 | 0.0844 | 3.43 | 0.33 |
| 40–49 | 0.161 | 4.25 | 0.40 |
| 50–59 | 0.595 | 8.16 | 0.49 |
| 60–69 | 1.93 | 11.8 | 0.63 |
| 70–79 | 4.28 | 16.6 | 0.69 |
| 80+ | 7.80 | 18.4 | 0.69 |

`f` and `h`: [Verity et al. 2020, Lancet Infect Dis](https://doi.org/10.1016/S1473-3099(20)30243-7),
Table 1 (point estimates, China, early 2020). `s`: [Davies et al. 2020, Nat Med](https://doi.org/10.1038/s41591-020-0962-9),
estimated clinical fraction (the 70+ value is used for 80+). Since nobody
dies without being hospitalised, the 0–9 fatality (0.0016%) is not modelled.

> **Data provenance.** These figures were transcribed from the publications.
> The environment in which version 1.0 was prepared could not reach the
> journals to re-check them automatically, so verify them against the papers
> before relying on age-specific results. Every value lives in one place,
> `src/pandemic_simulation/demographics.py`, and `tests/test_demographics.py`
> checks their internal consistency (`f ≤ h ≤ s`, fatality increasing with
> age).

## A day

Day 0 is a Monday; days 5 and 6 of every week are the weekend.

1. **Policy, before the day.** The scenario may change contact rates,
   vaccinate, etc.
2. **Households.** Every infectious individual exposes every member of their
   household with probability `p_house × i_infector`.
3. **Working days: commuting and work.** Each able worker (not isolated,
   hospitalised or dead) leaves home with probability
   `(1 − remote_work) × b`. Infectious commuters expose up to `cap` of their
   usual fellow commuters *who are also commuting that day*
   (`p_transport × i_infector`), then their present coworkers
   (`p_work × i_infector × b_target`).
4. **Weekends: shopping.** One able adult per household goes shopping. They
   use their nearest store with probability `q = store_preference / b`,
   otherwise the next one with probability `q`, and so on, the last
   candidate taking the remaining probability. Infectious shoppers expose
   everyone else in the same store (`p_store × i_infector × b_target`).
5. **Natural history**, as described above.
6. **Policy, after the day.** The scenario reacts to the day's figures.
7. **Census.** Counts per status, new infections (by place) and the
   lockdown level.

`b` is an individual's behaviour; `i = b` for symptomatic infections and
`i = 0.5 b` for asymptomatic ones.

### Combining exposures

All exposures are independent. A susceptible individual exposed with
probabilities `p₁ … pₖ` is infected with probability `1 − ∏(1 − pᵢ)`. A
single exposure therefore infects with probability `p`, and each additional
contact can only add risk.

Contact probabilities are **per infectious day**: with `p_house = 0.1`, a
housemate infectious for ten days infects about `1 − 0.9¹⁰ ≈ 65%` of their
household.

## Transmission tree and epidemiological estimates

Every infection is attributed to one of the exposures that could have caused
it, with probability proportional to its share of the infection hazard
`−log(1 − pᵢ)`, and logged with its day, its place and the episode of the
infector. From this tree:

* **Case reproduction number** `r_effective[t]`: mean number of secondary
  infections of the people infected on day `t`. It is exact for the simulated
  epidemic but only known once a cohort has stopped transmitting, so the last
  `longest_infection` days of a run (18 by default) are censored (NaN).
* **Initial reproduction number** `r_initial`: mean number of secondary
  infections of the episodes that started before 5% of the population was
  infected: the simulation's analogue of R0 for the scenario's conditions.
  It is NaN when the run ends before those episodes have stopped
  transmitting, rather than biased towards the seeds.
* **Generation interval**: mean delay between an infector's infection and the
  infections they cause, over infectors whose transmission is fully
  observed. It is not a parameter: it emerges from the delays, isolation and
  contacts.
* **Infections by place**: home, transport, work, stores, or other (imported
  and deliberate infections).

### Calibration

Per-contact probabilities are not observable; R0 is. `pandemic-sim
calibrate --target R` multiplies the four contact probabilities by a common
factor, found by bisection, until `r_initial` matches the target. It refuses
to proceed if the initial phase is not fully observed in every run. Every
evaluation reuses the same town and seeds, so the search is not misled by
noise. With the defaults, an unmitigated epidemic (scenario −1) starts at
R ≈ 4.2, at the top of ancestral-strain estimates. A factor of about 0.35
gives R0 = 2.5.

### Outcomes and uncertainty

Each run reports infections per inhabitant, deaths, peak hospitalisations,
the day of the epidemic peak, days with intensive care saturated, the initial
reproduction number and the generation interval. Ensembles report the mean
and the 2.5–97.5% range across runs: this is the spread of the epidemic
itself, not the uncertainty of the mean (shrink that by adding runs). Sweeps
reuse the same seeds for every value (common random numbers), so differences
between values are not blurred by unrelated noise.

## Scenarios

| Id | Name | Policy |
|---|---|---|
| −1 | just-a-flu | No restriction (`remote_work` 0.58, outside rates 0.1–0.2) |
| 0 | lockdown | Strict lockdown (`remote_work` 0.98, outside rates 0.01–0.02) |
| 1 | lift-after-quiet-period | Strict lockdown, softened one step after more than `quiet_days` days without a case |
| 2 | yoyo-lockdown | As 1, tightened again when daily cases exceed `bed_factor ×` ICU beds, at most once a week |
| 3 | loose-lockdown | Light restrictions, outside rates grow by `weekly_increase` every week, ample ICU capacity |
| 4 | rogue-citizens | Strict lockdown; every day some infectious people multiply their behaviour by `factor` |
| 5 | rogue-neighborhoods | Strict lockdown; residents of `n_blocks` random blocks multiply their behaviour by `factor` |
| 6 | travelers | Strict lockdown with `imported_per_day` imported cases |
| 7 | progressive-unlock | Rates interpolated from confined to normal life in 20% steps every two weeks while no one is in hospital; optionally stepped back when intensive care is saturated |
| 8 | volunteer-infection | 7 with relocking, plus one young adult volunteer per thousand inhabitants infected in isolation every day |
| 9 | vaccination | Partial restrictions, one-year immunity, elderly-first vaccination for 100 days at a decreasing rate |
| 10 | variants | 9 replayed for a range of variants: contagiousness (`C`), immune escape (`I`), mortality (`M`), hospitalisation (`H`), or mortality traded against hospitalisation (`MH`, `HM`). A deadlier variant also kills faster, shortening hospital stays |

*Softening* squares `remote_work` and `store_preference` and takes the square
root of every transmission probability; *tightening* is its exact inverse.

## Validation

`tests/test_validation.py` checks the simulator against analytic or
published expectations, with fixed seeds and tolerances of about four
standard errors:

* two infectious housemates infect with `1 − (1 − p b₁)(1 − p b₂)`;
* with everyone infected and ample intensive care, the share of each decade
  of age that is hospitalised, and that dies, reproduces Verity et al.;
* infections are attributed in proportion to their hazard, the reproduction
  number equals the mean offspring of each cohort, infections by place add up
  to new cases, and every infection is counted exactly once;
* no transmission means no new case; full lockdown still lets the virus
  spread within households;
* the emergent generation interval lies within 4–7 days (published estimates
  are about 5);
* the epidemic grows with every contact rate, saturated intensive care costs
  lives, more contagious variants kill more, and vaccinating the elderly
  saves lives;
* calibration reaches its target from above and below.

## Known limitations

* Contacts happen only at home, at work, in transport and in stores:
  schools, leisure and visits between households are not modelled.
* Children never work or shop, and every adult works.
* Infectiousness is constant over the infectious period rather than peaking
  around symptom onset.
* Testing and contact tracing are not modelled; self-isolation at onset and
  household isolation after a hospitalisation stand in for them.
* Clinical ratios date from early 2020 (ancestral strain, before vaccines and
  treatments improved) and come from Chinese data; the population is
  Moroccan.
* The care-shortage multiplier is a heuristic.
