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
    load_overrides,
    parse_assignments,
    parse_value,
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
            (lambda: DiseaseConfig(recovery_days=(10, 5)), "recovery_days"),
            (lambda: DiseaseConfig(latent_days=(-1, 5)), "latent_days"),
            (lambda: DiseaseConfig(immunity_days=(0, 5)), "immunity_days"),
            (lambda: DiseaseConfig(hospital_stay_days=(0.5, 3)), "hospital_stay_days"),
            (lambda: DiseaseConfig(isolation_compliance=1.5), "isolation_compliance"),
            (lambda: DiseaseConfig(icu_fraction=-0.1), "icu_fraction"),
            (lambda: DiseaseConfig(subclinical_infectiousness=2), "subclinical_infectiousness"),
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
        assert DiseaseConfig(recovery_days=(3, 9)).recovery_days == Bounds(3, 9)

    def test_configs_are_immutable(self):
        with pytest.raises(dataclasses.FrozenInstanceError):
            ContactRates().house = 0.1  # type: ignore[misc]

    def test_icu_beds_scale_with_population(self):
        config = SimulationConfig(population=PopulationConfig(n_individuals=20_000), icu_beds_per_1k=0.5)
        assert config.icu_beds == pytest.approx(10.0)

    def test_longest_infection_bounds_the_contagious_period(self):
        disease = DiseaseConfig(recovery_days=(10, 20), hospitalization_days=(8, 25))
        assert disease.longest_infection == 25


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


class TestParsing:
    @pytest.mark.parametrize(
        ("text", "value"),
        [("3", 3), ("0.25", 0.25), ("true", True), ("False", False), ("3,6", Bounds(3.0, 6.0)), ("1e-3", 0.001)],
    )
    def test_command_line_values(self, text, value):
        assert parse_value(text) == value

    @pytest.mark.parametrize("text", ["abc", "1,2,3"])
    def test_unreadable_values(self, text):
        with pytest.raises(ConfigError):
            parse_value(text)

    def test_assignments(self):
        assert parse_assignments(["rates.house=0.3", " disease.latent_days = 2,4"]) == {
            "rates.house": 0.3,
            "disease.latent_days": Bounds(2.0, 4.0),
        }
        with pytest.raises(ConfigError, match="PATH=VALUE"):
            parse_assignments(["rates.house"])

    def test_experiment_files_map_tables_to_nested_fields(self, tmp_path):
        path = tmp_path / "experiment.toml"
        path.write_text(
            "n_days = 90\n[population]\nn_individuals = 500\n[disease]\nlatent_days = [2, 4]\n", encoding="utf-8"
        )
        overrides = load_overrides(path)
        assert overrides == {"n_days": 90, "population.n_individuals": 500, "disease.latent_days": Bounds(2.0, 4.0)}
        config = with_overrides(SimulationConfig(), overrides)
        assert config.disease.latent_days == Bounds(2, 4)

    def test_experiment_file_ranges_have_two_ends(self, tmp_path):
        path = tmp_path / "bad.toml"
        path.write_text("[disease]\nlatent_days = [2, 4, 6]\n", encoding="utf-8")
        with pytest.raises(ConfigError, match=r"disease\.latent_days"):
            load_overrides(path)


def test_booleans_are_not_probabilities():
    # Regression: --set rates.house=true used to be accepted as probability 1.
    with pytest.raises(ConfigError, match="house"):
        ContactRates(house=True)


def test_onset_needs_at_least_one_day():
    with pytest.raises(ConfigError, match="at least one day"):
        DiseaseConfig(latent_days=(0, 1), presymptomatic_days=(0, 1))
