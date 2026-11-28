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

## Health statuses

```
HEALTHY ──infection──▶ INFECTED ──┬──▶ HOSPITALIZED ──┐
   ▲                              └──▶ ISOLATED ──────┼──▶ DEAD
   │                                                  └──▶ IMMUNE ──waning──┐
   └────────────────────────────────────────────────────────────────────────┘
```

Each individual draws four durations once, uniformly in configurable
ranges: incubation (`contagion_days`), time to hospitalisation, time to the
outcome, and length of immunity. They keep them for life: a reinfection
replays the same timeline.

Delays count from the day of infection: someone infected on day `t` with an
incubation of `d` days is contagious from day `t + d`. Likewise, with a
hospitalisation (or outcome) delay of `d` days, the hospitalisation (or
death or recovery) shows from day `t + d`. Immunity lasts its full duration
from the day after recovery. Hospitalisation, outcome and immunity delays
are at least one day.

* **Contagious** means `INFECTED` and past incubation. Isolated and
  hospitalised patients infect nobody.
* **Hospitalisation** is decided once, on the hospitalisation day, with the
  age-specific probability (× `hospitalization_multiplier`). The patient's
  infected household members isolate.
* **Self-isolation**: every day, an infected individual isolates with
  probability `symptom_rate / outcome_duration`, so that over the illness
  roughly `symptom_rate` of them do.
* **Outcome**: on the outcome day, carriers die with the age-specific
  infection fatality rate (× `mortality_multiplier`). For hospitalised
  patients it is multiplied by the ICU pressure
  `max(1, hospitalised / ICU beds)`. Everyone else recovers.
* **Waning**: immune individuals become healthy again after their immunity
  duration.

Age-specific rates (by decade, the last row covers 80+):

| Age | Fatality | Hospitalisation | Self-isolation |
|---|---|---|---|
| 0–9 | 0.0 | 0.03 | 0.0 |
| 10–19 | 0.02 | 0.01 | 0.009 |
| 20–29 | 0.02 | 0.025 | 0.022 |
| 30–39 | 0.02 | 0.025 | 0.034 |
| 40–49 | 0.04 | 0.025 | 0.061 |
| 50–59 | 0.013 | 0.074 | 0.076 |
| 60–69 | 0.036 | 0.122 | 0.124 |
| 70–79 | 0.08 | 0.158 | 0.124 |
| 80+ | 0.148 | 0.172 | 0.258 |

Sources: fatality from
[worldometers](https://www.worldometers.info/coronavirus/coronavirus-age-sex-demographics/)
(spring 2020), hospitalisation from
[CDC COVID-NET](https://gis.cdc.gov/grasp/COVIDNet/COVID19_5.html), symptoms
from [arXiv:2006.08471](https://arxiv.org/pdf/2006.08471.pdf) times an
"adoption rate" growing with age. These are early-pandemic figures, kept for
continuity with the published articles; the 40–49 and 50–59 fatality values
are not monotone in age and should be revisited before drawing conclusions
about specific age groups.

## A day

Day 0 is a Monday; days 5 and 6 of every week are the weekend.

1. **Policy, before the day.** The scenario may change contact rates,
   vaccinate, etc.
2. **Households.** Every contagious individual exposes every member of
   their household with probability `p_house × b_infector`.
3. **Working days: commuting and work.** Each able worker (not isolated,
   hospitalised or dead) leaves home with probability
   `(1 − remote_work) × b`. Contagious commuters expose up to `cap` of their
   usual fellow commuters *who are also commuting that day*
   (`p_transport × b_infector`), then their present coworkers
   (`p_work × b_infector × b_target`).
4. **Weekends: shopping.** One able adult per household goes shopping. They
   use their nearest store with probability `q = store_preference / b`,
   otherwise the next one with probability `q`, and so on, the last
   candidate taking the remaining probability. Contagious shoppers expose
   everyone else in the same store (`p_store × b_infector × b_target`).
5. **Disease progression**, as described above.
6. **Policy, after the day.** The scenario reacts to the day's figures.
7. **Census.** Counts per status, new cases, contagious individuals, the
   daily reproduction proxy `new / (1 + contagious)` and the lockdown level.

### Combining exposures

All exposures are independent. A susceptible individual exposed to
contagious contacts with probabilities `p₁ … pₖ` is infected with
probability `1 − ∏(1 − pᵢ)`. A single exposure therefore infects with
probability `p`, and each additional contagious contact can only add risk.

Contact probabilities are **per contagious day**: with `p_house = 0.1`, a
housemate contagious for ten days infects about `1 − 0.9¹⁰ ≈ 65%` of their
household.

## Scenarios

| Id | Name | Policy |
|---|---|---|
| −1 | just-a-flu | No restriction (`remote_work` 0.58, outside rates 0.1–0.2) |
| 0 | lockdown | Strict lockdown (`remote_work` 0.98, outside rates 0.01–0.02) |
| 1 | lift-after-quiet-period | Strict lockdown, softened one step after more than `quiet_days` days without a case |
| 2 | yoyo-lockdown | As 1, tightened again when daily cases exceed `bed_factor ×` ICU beds, at most once a week |
| 3 | loose-lockdown | Light restrictions, outside rates grow by `weekly_increase` every week, ample ICU capacity |
| 4 | rogue-citizens | Strict lockdown; every day some contagious people multiply their behaviour by `factor` |
| 5 | rogue-neighborhoods | Strict lockdown; residents of `n_blocks` random blocks multiply their behaviour by `factor` |
| 6 | travelers | Strict lockdown with `imported_per_day` imported cases |
| 7 | progressive-unlock | Rates interpolated from confined to normal life in 20% steps every two weeks while no one is in hospital; optionally stepped back when ICU beds run out |
| 8 | volunteer-infection | 7 with relocking, plus one young adult volunteer per thousand inhabitants infected in isolation every day |
| 9 | vaccination | Partial restrictions, one-year immunity, elderly-first vaccination for 100 days at a decreasing rate |
| 10 | variants | 9 replayed for a range of variants: contagiousness (`C`), immune escape (`I`), mortality (`M`), hospitalisation (`H`), or mortality traded against hospitalisation (`MH`, `HM`). A deadlier variant also kills faster, shortening the contagious period |

*Softening* squares `remote_work` and `store_preference` and takes the
square root of every transmission probability; *tightening* is its exact
inverse.

## Validation

`tests/test_validation.py` checks the simulator against analytic
expectations with fixed seeds and tolerances of about four standard errors:

* two contagious housemates infect with `1 − (1 − p b₁)(1 − p b₂)`;
* when everyone is infected with ample ICU capacity, deaths per decade of
  age match the fatality table;
* no transmission means no new case; every infection is counted exactly
  once in `new_cases`; the daily reproduction proxy matches its definition;
* full lockdown still lets the virus spread within households;
* the epidemic grows with every contact rate, ICU saturation costs lives,
  more contagious variants kill more, and vaccinating the elderly saves
  lives.

## Known limitations

* Contacts happen only at home, at work, in transport and in stores:
  schools, leisure and visits between households are not modelled.
* Children never work or shop, and every adult works.
* Testing, contact tracing and asymptomatic carriers are not modelled
  separately; self-isolation stands in for them.
* Clinical rates date from spring 2020 and do not account for treatment
  improvements or vaccines other than the explicit scenarios.
