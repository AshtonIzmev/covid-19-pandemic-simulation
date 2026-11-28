import pytest

from pandemic_simulation import ConfigError, get_scenario
from pandemic_simulation.calibration import calibrate_transmission, scale_transmission
from pandemic_simulation.config import ContactRates

SMALL = {"population.n_individuals": 2000, "n_days": 90, "initial_infections": 10}


def calibrate(target, scenario_id=-1, **overrides):
    scenario = get_scenario(scenario_id)
    return calibrate_transmission(scenario, scenario.configure({**SMALL, **overrides}), {}, target, n_runs=4, seed=3)


def test_scaling_multiplies_contact_probabilities_but_not_behaviour():
    rates = scale_transmission(ContactRates(house=0.4, work=0.1, store=0.2, transport=0.3, remote_work=0.5), 3.0)
    assert rates.house == 1.0  # capped
    assert (rates.work, rates.store, rates.transport) == pytest.approx((0.3, 0.6, 0.9))
    assert rates.remote_work == 0.5


@pytest.mark.parametrize("target", [1.5, 6.0])  # below and above the default reproduction number
def test_calibration_reaches_the_target_from_either_side(target):
    result = calibrate(target)
    assert result.converged
    assert result.r_initial.mean == pytest.approx(target, rel=0.05)
    assert (result.scale < 1) == (target < 4)
    assert result.evaluations[0][0] == 1.0
    assert result.rates.house == pytest.approx(min(1.0, 0.5 * result.scale))


def test_unreachable_targets_are_reported_as_not_converged():
    result = calibrate(1000.0)
    assert not result.converged


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"target": 0.0}, "positive"),
        ({"target": 2.0, "scenario_id": 7}, "cannot be calibrated"),
        ({"target": 2.0, "n_days": 20}, "simulated days"),
        ({"target": 2.0, "initial_infections": 0}, "seed some infections"),
        ({"target": 2.0, "n_days": 30, "population.n_individuals": 20000}, "did not end in time"),
    ],
)
def test_invalid_calibrations_are_refused(kwargs, message):
    with pytest.raises(ConfigError, match=message):
        calibrate(**kwargs)
