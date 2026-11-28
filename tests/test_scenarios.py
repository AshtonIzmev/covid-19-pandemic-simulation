import numpy as np
import pytest

from pandemic_simulation import SCENARIOS, ConfigError, get_scenario
from pandemic_simulation.config import Bounds, SimulationConfig
from pandemic_simulation.scenarios import parse_bool, variant_factors

#: Valid command-line parameters for every scenario.
EXAMPLE_PARAMS = {
    -1: [],
    0: [],
    1: ["14"],
    2: ["7", "1", "2"],
    3: ["0.05"],
    4: ["1", "10"],
    5: ["4", "10"],
    6: ["5"],
    7: ["true"],
    8: ["30"],
    9: ["-1"],
    10: ["-1", "C", "false"],
}


def test_every_scenario_has_an_example():
    assert set(EXAMPLE_PARAMS) == set(SCENARIOS)


@pytest.mark.parametrize("scenario_id", sorted(SCENARIOS))
def test_every_scenario_builds_a_valid_configuration_and_policy(scenario_id):
    scenario = get_scenario(scenario_id)
    params = scenario.parse_parameters(EXAMPLE_PARAMS[scenario_id])
    assert isinstance(scenario.configure(), SimulationConfig)
    assert scenario.make_policy(params) is not None


def test_unknown_scenario():
    with pytest.raises(ConfigError, match="unknown scenario 42"):
        get_scenario(42)


def test_parameter_count_is_checked_with_a_helpful_message():
    with pytest.raises(ConfigError, match=r"takes 3 parameter\(s\) \[quiet_days, bed_factor, max_strength\], got 1"):
        get_scenario(2).parse_parameters(["7"])


def test_parameters_are_converted_and_validated():
    assert get_scenario(4).parse_parameters(["3", "2.5"]) == {"rogues_per_day": 3, "factor": 2.5}
    with pytest.raises(ConfigError, match="rogues_per_day"):
        get_scenario(4).parse_parameters(["three", "2.5"])
    with pytest.raises(ConfigError, match="variant_kind"):
        get_scenario(10).parse_parameters(["-1", "X", "false"])


def test_negative_vaccination_rate_means_the_moroccan_rate():
    assert get_scenario(9).parse_parameters(["-1"])["daily_vaccination_rate"] == pytest.approx(0.00428)


@pytest.mark.parametrize(("raw", "value"), [("true", True), ("1", True), ("Yes", True), ("false", False), ("0", False)])
def test_booleans_are_parsed_strictly(raw, value):
    # Regression: bool("0") is True, which once turned relocking on with --extra 0.
    assert parse_bool(raw) is value


def test_ambiguous_booleans_are_rejected():
    with pytest.raises(ValueError, match="boolean"):
        parse_bool("maybe")
    assert parse_bool(True) is True


def test_user_settings_override_scenario_settings():
    scenario = get_scenario(-1)
    assert scenario.configure().rates.work == 0.1
    assert scenario.configure({"rates.work": 0.3}).rates.work == 0.3


def test_a_scenario_seed_larger_than_the_town_is_explained():
    with pytest.raises(ConfigError, match=r"scenario 1 .* starts with 50 infections, more than the 30 individuals"):
        get_scenario(1).configure({"population.n_individuals": 30})
    assert get_scenario(1).configure({"population.n_individuals": 30, "initial_infections": 3}).initial_infections == 3


def test_rate_controlling_scenarios_are_flagged():
    assert {s.id for s in SCENARIOS.values() if s.controls_rates} == {7, 8}


class TestVariants:
    def test_the_studied_factor_sweeps_while_the_others_stay_neutral(self):
        assert variant_factors("C", 0, 4, False) == (0.25, 1.0, 1.0, 1.0)
        assert variant_factors("I", 2, 4, False) == (1.0, 2.0, 1.0, 1.0)
        assert variant_factors("MH", 4, 4, False) == (1.0, 1.0, 1.75, 0.25)
        assert variant_factors("HM", 4, 4, False) == (1.0, 1.0, 0.25, 1.75)

    def test_genetic_cost_normalises_without_compounding(self):
        # Regression: factors used to be re-normalised cumulatively across the sweep.
        for index in range(5):
            factors = variant_factors("M", index, 5, True)
            assert sum(factors) == pytest.approx(1.0)
            assert factors[2] / factors[0] == pytest.approx(0.25 + 1.5 * index / 5)

    def test_unknown_kind(self):
        with pytest.raises(ConfigError):
            variant_factors("Z", 0, 1, False)

    def test_sweep_derives_each_variant_from_the_base_configuration(self):
        scenario = get_scenario(10)
        base = scenario.configure()
        params = scenario.parse_parameters(["-1", "M", "false"])
        variants = scenario.sweep(base, params, 2)
        assert [label for label, _ in variants] == [0.25, 1.0]
        deadly = variants[0][1]
        assert deadly.disease.mortality_multiplier == 0.25
        assert deadly.disease.hospital_stay_days == Bounds(5 / 0.25, 21 / 0.25)
        assert deadly.rates == base.rates

    def test_contagious_variants_scale_every_place_but_stay_probabilities(self):
        scenario = get_scenario(10)
        base = scenario.configure({"rates.house": 0.9})
        variants = scenario.sweep(base, scenario.parse_parameters(["-1", "C", "false"]), 2)
        contagious = variants[1][1]
        assert contagious.rates.house == 0.9  # 0.9 * 1.0
        assert np.isclose(variants[0][1].rates.work, base.rates.work * 0.25)
