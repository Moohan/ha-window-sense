"""Independent synthetic physics candidate tests."""
import pytest
from engine.features import SensorReading
from engine.predictive import PredictiveEngine, humidity_ratio

def test_humidity_ratio_matches_known_vapour_pressure():
    assert humidity_ratio(20, 50) == pytest.approx(7.26, abs=0.1)
    with pytest.raises(ValueError):
        humidity_ratio(20, 150)

@pytest.mark.parametrize("outside, direction", [(5, -1), (35, 1)])
def test_directional_open_and_close_after_learning(outside, direction):
    model = PredictiveEngine()
    stamp = 1000
    for _ in range(50):
        model.process_reading(SensorReading(stamp, 21, outside))
        stamp += 300
    assert model.thermal.ready
    temp = 21.0
    states = []
    for _ in range(8):
        temp += direction * 0.65
        states.append(model.process_reading(SensorReading(stamp, temp, outside)))
        stamp += 300
    assert any(state.is_open is True for state in states)
    # Closure without waiting for temperature to recover.
    for _ in range(12):
        state = model.process_reading(SensorReading(stamp, temp, outside))
        stamp += 300
    assert state.is_open is False

def test_no_contrast_is_unknown_even_after_learning():
    model = PredictiveEngine()
    for minute in range(0, 181, 5):
        result = model.process_reading(SensorReading(minute*60, 21, 21))
    assert model.thermal.ready
    assert result.is_open is None
    assert result.score is None

def test_gap_and_duplicate_do_not_train():
    model = PredictiveEngine()
    model.process_reading(SensorReading(1000, 20, 5))
    assert model.process_reading(SensorReading(1000, 19, 5)).readiness == "degraded"
    assert model.process_reading(SensorReading(3000, 19, 5)).is_open is None
    assert model.thermal.trusted_seconds == 0

def test_persisted_predictive_parameters_do_not_restore_old_open_state():
    model = PredictiveEngine()
    for minute in range(0, 181, 5):
        model.process_reading(SensorReading(minute*60, 21, 5))
    saved = model.export_model()
    restored = PredictiveEngine()
    assert restored.restore_model(saved, now=181*60)
    assert restored.thermal.ready
    assert restored.previous is None
    assert restored.probability == 0.05
    assert not restored.restore_model({**saved, "coefficients": [float("nan"), 0, 1, 0]}, now=181*60)
