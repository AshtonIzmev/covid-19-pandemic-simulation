import dataclasses
import math

import pytest

from pandemic_simulation.config import (
    Bounds,
    ConfigError,
    ContactRates,
    DiseaseConfig,
    PopulationConfig,
    SimulationConfig,
    with_overrides,
)


class TestValidation:
    @pytest.mark.parametrize(
        ("factory", "message"),
        [
            (lambda: PopulationConfig(n_individuals=1), "n_individuals"),
            (lambda: PopulationConfig(n_individuals=10.5), "n_individuals"),
            (lambda: PopulationConfig(n_individuals=True), "n_individuals"),
            (lambda: PopulationConfig(store_choices=0), "store_choices"),
            (lambda: ContactRates(house=1.2), "house"),
            (lambda: ContactRates(remote_work=-0.1), "remote_work"),
            (lambda: DiseaseConfig(outcome_days=(10, 5)), "outcome_days"),
            (lambda: DiseaseConfig(contagion_days=(-1, 5)), "contagion_days"),
            (lambda: DiseaseConfig(immunity_days=(0, 5)), "immunity_days"),
            (lambda: DiseaseConfig(outcome_days=(0.5, 3)), "outcome_days"),
            (lambda: DiseaseConfig(hospitalization_days=(0, 3)), "hospitalization_days"),
            (lambda: DiseaseConfig(mortality_multiplier=0), "mortality_multiplier"),
            (lambda: SimulationConfig(n_days=0), "n_days"),
            (lambda: SimulationConfig(initial_infections=5000), "initial_infections"),
            (lambda: SimulationConfig(icu_beds_per_1k=0), "icu_beds_per_1k"),
            (lambda: SimulationConfig(icu_beds_per_1k=math.inf), "icu_beds_per_1k"),
        ],
    )
    def test_out_of_range_values_are_rejected_with_the_field_name(self, factory, message):
        with pytest.raises(ConfigError, match=message):
            factory()

    def test_bounds_given_as_tuples_are_normalised(self):
        assert DiseaseConfig(outcome_days=(3, 9)).outcome_days == Bounds(3, 9)

    def test_configs_are_immutable(self):
        with pytest.raises(dataclasses.FrozenInstanceError):
            ContactRates().house = 0.1  # type: ignore[misc]

    def test_available_beds_scale_with_population(self):
        config = SimulationConfig(population=PopulationConfig(n_individuals=20_000), icu_beds_per_1k=0.5)
        assert config.available_beds == pytest.approx(10.0)


class TestContactRates:
    def test_tighten_undoes_soften(self):
        rates = ContactRates()
        back = rates.soften().tighten()
        for f in dataclasses.fields(ContactRates):
            assert getattr(back, f.name) == pytest.approx(getattr(rates, f.name))

    def test_softening_lowers_the_lockdown_strength(self):
        rates = ContactRates()
        assert rates.soften().lockdown_strength < rates.lockdown_strength < rates.tighten().lockdown_strength

    def test_lockdown_strength_is_infinite_when_no_contact_is_possible(self):
        closed = ContactRates(remote_work=1.0, store_preference=1.0, house=0.0, work=0.0, store=0.0, transport=0.0)
        assert closed.lockdown_strength == math.inf

    def test_interpolate_hits_both_ends_and_the_middle(self):
        a = ContactRates(house=0.2, work=0.0)
        b = ContactRates(house=0.6, work=0.1)
        assert ContactRates.interpolate(a, b, 0.0) == a
        assert ContactRates.interpolate(a, b, 1.0) == b
        middle = ContactRates.interpolate(a, b, 0.5)
        assert middle.house == pytest.approx(0.4)
        assert middle.work == pytest.approx(0.05)

    def test_interpolate_rejects_progress_outside_unit_interval(self):
        with pytest.raises(ConfigError):
            ContactRates.interpolate(ContactRates(), ContactRates(), 1.5)


class TestOverrides:
    def test_nested_paths_replace_only_the_named_fields(self):
        config = with_overrides(SimulationConfig(), {"rates.house": 0.3, "population.n_individuals": 50, "n_days": 9})
        assert (config.rates.house, config.population.n_individuals, config.n_days) == (0.3, 50, 9)
        assert config.rates.work == ContactRates().work

    def test_unknown_fields_are_reported(self):
        with pytest.raises(ConfigError, match="no field 'rate'"):
            with_overrides(SimulationConfig(), {"rate.house": 0.3})

    def test_overrides_are_validated_together(self):
        # A large seed count is only valid together with a large population.
        config = with_overrides(SimulationConfig(), {"population.n_individuals": 10_000, "initial_infections": 5000})
        assert config.initial_infections == 5000
