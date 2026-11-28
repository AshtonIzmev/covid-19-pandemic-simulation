"""The scenario catalogue.

A :class:`Scenario` is declarative: the configuration values it sets, the
parameters it accepts, and a factory for the :class:`~pandemic_simulation.engine.Policy`
that drives it. All scenarios share the same engine.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from pandemic_simulation import policies
from pandemic_simulation.config import Bounds, ConfigError, PopulationConfig, SimulationConfig, with_overrides
from pandemic_simulation.engine import Policy


def parse_bool(value: str | bool) -> bool:
    """Read a command-line boolean; ``bool("0")`` would be ``True``."""
    if isinstance(value, bool):
        return value
    normalized = value.strip().lower()
    if normalized in ("true", "1", "yes", "y", "on"):
        return True
    if normalized in ("false", "0", "no", "n", "off"):
        return False
    raise ValueError(f"cannot read {value!r} as a boolean")


@dataclass(frozen=True)
class Parameter:
    """A scenario parameter, passed positionally on the command line."""

    name: str
    parse: Callable[[str], Any]
    help: str
    choices: tuple[str, ...] = ()

    def read(self, raw: str) -> Any:
        if self.choices and raw not in self.choices:
            raise ConfigError(f"{self.name} must be one of {list(self.choices)}, got {raw!r}")
        try:
            return self.parse(raw)
        except ValueError as exc:
            raise ConfigError(f"invalid value for {self.name}: {raw!r} ({exc})") from exc


#: Turns a base configuration and the scenario parameters into labelled variants.
SweepBuilder = Callable[[SimulationConfig, Mapping[str, Any], int], list[tuple[float, SimulationConfig]]]


@dataclass(frozen=True)
class Scenario:
    id: int
    name: str
    summary: str
    make_policy: Callable[[Mapping[str, Any]], Policy]
    #: Configuration values set by the scenario, as dotted paths. Explicit user
    #: settings take precedence over them.
    settings: Mapping[str, Any] = field(default_factory=dict)
    parameters: tuple[Parameter, ...] = ()
    #: The policy sets contact rates itself, so user-supplied rates are ignored.
    controls_rates: bool = False
    #: When set, the scenario runs once per variant and reports deaths per variant.
    sweep: SweepBuilder | None = None
    sweep_parameter: str = ""

    def parse_parameters(self, raw: Sequence[str]) -> dict[str, Any]:
        if len(raw) != len(self.parameters):
            expected = ", ".join(p.name for p in self.parameters) or "none"
            raise ConfigError(
                f"scenario {self.id} ({self.name}) takes {len(self.parameters)} parameter(s) "
                f"[{expected}], got {len(raw)}: {list(raw)}"
            )
        return {p.name: p.read(value) for p, value in zip(self.parameters, raw, strict=True)}

    def configure(self, overrides: Mapping[str, Any] | None = None) -> SimulationConfig:
        """Library defaults, then the scenario's settings, then ``overrides``."""
        overrides = dict(overrides or {})
        seeded = self.settings.get("initial_infections")
        n = overrides.get("population.n_individuals", PopulationConfig().n_individuals)
        if seeded is not None and "initial_infections" not in overrides and seeded > n:
            raise ConfigError(
                f"scenario {self.id} ({self.name}) starts with {seeded} infections, more than the {n} "
                "individuals: set initial_infections (--initial-infections) or a larger population"
            )
        config: SimulationConfig = with_overrides(SimulationConfig(), {**self.settings, **overrides})
        return config


def _rates(
    remote_work: float, store_preference: float, house: float, work: float, store: float, transport: float
) -> dict[str, float]:
    return {
        "rates.remote_work": remote_work,
        "rates.store_preference": store_preference,
        "rates.house": house,
        "rates.work": work,
        "rates.store": store,
        "rates.transport": transport,
    }


#: Strict lockdown with little store transmission, seeded with 50 cases.
STRICT_LOCKDOWN = {**_rates(0.98, 0.95, 0.5, 0.01, 0.001, 0.01), "initial_infections": 50}

VARIANT_KINDS = ("C", "I", "M", "H", "MH", "HM")
#: Position, in the tuple returned by :func:`variant_factors`, of the factor each kind studies.
_SWEPT_FACTOR = {"C": 0, "I": 1, "M": 2, "H": 3, "MH": 2, "HM": 3}


def variant_factors(
    kind: str, index: int, n_variants: int, restrict_genetic_cost: bool
) -> tuple[float, float, float, float]:
    """``(contagiousness, immune_escape, mortality, hospitalization)`` multipliers of one variant.

    The studied factor sweeps ``[0.25, 1.75)`` (immune escape: ``[1, 3)``) while the
    others stay at 1. ``MH`` raises mortality while lowering hospitalisation,
    ``HM`` does the opposite.
    Under ``restrict_genetic_cost`` the four factors are normalised to sum to 1.
    """
    if kind not in VARIANT_KINDS:
        raise ConfigError(f"unknown variant kind {kind!r}, expected one of {list(VARIANT_KINDS)}")
    step = index / n_variants
    contagion = escape = mortality = hospital = 1.0
    if kind == "C":
        contagion = 0.25 + 1.5 * step
    elif kind == "I":
        escape = 1.0 + 2.0 * step
    elif kind == "M":
        mortality = 0.25 + 1.5 * step
    elif kind == "H":
        hospital = 0.25 + 1.5 * step
    elif kind == "MH":
        mortality = 0.25 + 1.5 * step
        hospital = 1.75 - 1.5 * step
    else:  # "HM"
        hospital = 0.25 + 1.5 * step
        mortality = 1.75 - 1.5 * step
    if restrict_genetic_cost:
        total = contagion + escape + mortality + hospital
        contagion, escape, mortality, hospital = (
            contagion / total,
            escape / total,
            mortality / total,
            hospital / total,
        )
    return contagion, escape, mortality, hospital


def _variant_sweep(
    base: SimulationConfig, params: Mapping[str, Any], n_variants: int
) -> list[tuple[float, SimulationConfig]]:
    kind = params["variant_kind"]
    variants = []
    for index in range(n_variants):
        c, i, m, h = variant_factors(kind, index, n_variants, params["restrict_genetic_cost"])
        # The plot axis shows the studied factor itself, before any normalisation.
        label = variant_factors(kind, index, n_variants, restrict_genetic_cost=False)[_SWEPT_FACTOR[kind]]
        r, d = base.rates, base.disease
        rates = dataclasses.replace(
            r,
            house=min(1.0, r.house * c),
            work=min(1.0, r.work * c),
            store=min(1.0, r.store * c),
            transport=min(1.0, r.transport * c),
        )
        disease = dataclasses.replace(
            d,
            mortality_multiplier=m,
            hospitalization_multiplier=h,
            # A deadlier variant also kills faster.
            hospital_stay_days=Bounds(max(1.0, d.hospital_stay_days.low / m), max(1.0, d.hospital_stay_days.high / m)),
            hospitalization_days=Bounds(
                max(1.0, d.hospitalization_days.low / h), max(1.0, d.hospitalization_days.high / h)
            ),
            immunity_days=Bounds(max(1, int(d.immunity_days.low / i)), max(1, int(d.immunity_days.high / i))),
        )
        variants.append((label, dataclasses.replace(base, rates=rates, disease=disease)))
    return variants


def _vaccination_rate(raw: str) -> float:
    rate = float(raw)
    return policies.MOROCCAN_DAILY_VACCINATION_RATE if rate < 0 else rate


_VACCINATION_RATE = Parameter(
    "daily_vaccination_rate", _vaccination_rate, "share of the population vaccinated per day (negative: Moroccan rate)"
)

SCENARIOS: dict[int, Scenario] = {
    s.id: s
    for s in (
        Scenario(
            id=-1,
            name="just-a-flu",
            summary="No restrictions at all: the epidemic runs its natural course.",
            settings={**_rates(0.58, 0.3, 0.5, 0.1, 0.2, 0.1), "initial_infections": 5},
            make_policy=lambda p: policies.NoIntervention(),
        ),
        Scenario(
            id=0,
            name="lockdown",
            summary="Strict lockdown from day one, never lifted.",
            settings={**_rates(0.98, 0.95, 0.5, 0.01, 0.02, 0.01), "initial_infections": 5},
            make_policy=lambda p: policies.NoIntervention(),
        ),
        Scenario(
            id=1,
            name="lift-after-quiet-period",
            summary="Loosen the lockdown one step each time no new case appears for a while.",
            settings=STRICT_LOCKDOWN,
            parameters=(Parameter("quiet_days", float, "days without a new case before loosening"),),
            make_policy=lambda p: policies.LoosenAfterQuietPeriod(p["quiet_days"]),
        ),
        Scenario(
            id=2,
            name="yoyo-lockdown",
            summary="Loosen after quiet periods, tighten again when cases threaten hospital capacity.",
            settings=STRICT_LOCKDOWN,
            parameters=(
                Parameter("quiet_days", float, "days without a new case before loosening"),
                Parameter("bed_factor", float, "tighten when daily cases exceed ICU beds times this factor"),
                Parameter("max_strength", float, "never tighten beyond this lockdown strength"),
            ),
            make_policy=lambda p: policies.YoyoLockdown(p["quiet_days"], p["bed_factor"], p["max_strength"]),
        ),
        Scenario(
            id=3,
            name="loose-lockdown",
            summary="Light restrictions that erode every week (herd immunity strategy).",
            settings={**_rates(0.58, 0.3, 0.5, 0.01, 0.001, 0.01), "initial_infections": 50, "icu_beds_per_1k": 100.0},
            parameters=(Parameter("weekly_increase", float, "weekly relative growth of outside-home transmission"),),
            make_policy=lambda p: policies.WeeklyContactIncrease(p["weekly_increase"]),
        ),
        Scenario(
            id=4,
            name="rogue-citizens",
            summary="Strict lockdown, but some contagious people stop respecting it every day.",
            settings=STRICT_LOCKDOWN,
            parameters=(
                Parameter("rogues_per_day", int, "contagious individuals turning rogue each day"),
                Parameter("factor", float, "behaviour multiplier applied to rogues"),
            ),
            make_policy=lambda p: policies.RogueCitizens(p["rogues_per_day"], p["factor"]),
        ),
        Scenario(
            id=5,
            name="rogue-neighborhoods",
            summary="Strict lockdown, but a few neighbourhoods ignore it.",
            settings=STRICT_LOCKDOWN,
            parameters=(
                Parameter("n_blocks", int, "number of non-compliant city blocks"),
                Parameter("factor", float, "behaviour multiplier applied to their residents"),
            ),
            make_policy=lambda p: policies.RogueNeighborhoods(p["n_blocks"], p["factor"]),
        ),
        Scenario(
            id=6,
            name="travelers",
            summary="Strict lockdown with a steady flow of imported cases.",
            settings={**STRICT_LOCKDOWN, "rates.store": 0.02},
            parameters=(Parameter("imported_per_day", int, "healthy individuals infected from outside each day"),),
            make_policy=lambda p: policies.ImportedCases(p["imported_per_day"]),
        ),
        Scenario(
            id=7,
            name="progressive-unlock",
            summary="Lift the lockdown in 20% steps while hospitals are empty, optionally relock when full.",
            settings={"initial_infections": 5},
            parameters=(Parameter("relock", parse_bool, "step the lockdown back up when ICU beds run out"),),
            controls_rates=True,
            make_policy=lambda p: policies.ProgressiveUnlock(relock=p["relock"]),
        ),
        Scenario(
            id=8,
            name="volunteer-infection",
            summary="Progressive unlock plus daily isolated infection of young adult volunteers.",
            settings={"initial_infections": 5},
            parameters=(Parameter("max_age", int, "oldest age accepted for volunteers"),),
            controls_rates=True,
            make_policy=lambda p: policies.Combined(
                (policies.ProgressiveUnlock(relock=True), policies.VolunteerInfection(p["max_age"]))
            ),
        ),
        Scenario(
            id=9,
            name="vaccination",
            summary="Partial restrictions, one-year immunity, and an elderly-first vaccination campaign.",
            settings={
                **_rates(0.5, 0.5, 0.5, 0.05, 0.02, 0.01),
                "initial_infections": 5,
                "disease.immunity_days": Bounds(270, 450),
            },
            parameters=(_VACCINATION_RATE,),
            make_policy=lambda p: policies.ElderlyFirstVaccination(p["daily_vaccination_rate"]),
        ),
        Scenario(
            id=10,
            name="variants",
            summary="Scenario 9 replayed for a range of virus variants; reports the death toll of each.",
            settings={
                **_rates(0.5, 0.5, 0.5, 0.05, 0.02, 0.01),
                "initial_infections": 5,
                "disease.immunity_days": Bounds(270, 450),
            },
            parameters=(
                _VACCINATION_RATE,
                Parameter(
                    "variant_kind",
                    str,
                    "C: contagiousness, I: immune escape, M: mortality, "
                    "H: hospitalisation, MH/HM: mortality vs hospitalisation",
                    VARIANT_KINDS,
                ),
                Parameter("restrict_genetic_cost", parse_bool, "normalise the variant factors to a fixed budget"),
            ),
            make_policy=lambda p: policies.ElderlyFirstVaccination(p["daily_vaccination_rate"]),
            sweep=_variant_sweep,
            sweep_parameter="variant factor",
        ),
    )
}


def get_scenario(scenario_id: int) -> Scenario:
    try:
        return SCENARIOS[scenario_id]
    except KeyError:
        raise ConfigError(f"unknown scenario {scenario_id}, expected one of {sorted(SCENARIOS)}") from None
