"""Regression tests for timestamp handling and compact persistence."""
from engine.features import SensorReading
from engine.inference import WindowInferenceEngine

def test_duplicate_report_does_not_advance_state():
    engine = WindowInferenceEngine()
    first = engine.process_reading(SensorReading(1000, 20, 5))
    duplicate = engine.process_reading(SensorReading(1000, 18, 5))
    assert duplicate is first
    assert len(engine.feature_extractor.history) == 1

def test_gap_resets_observation_history():
    engine = WindowInferenceEngine()
    engine.process_reading(SensorReading(1000, 20, 5))
    state = engine.process_reading(SensorReading(2000, 19, 5))
    assert state.readiness == "learning"
    assert state.features.sample_count == 1

def test_model_restore_is_validated():
    engine = WindowInferenceEngine()
    engine.process_reading(SensorReading(1000, 20, 5))
    model = engine.export_model()
    other = WindowInferenceEngine()
    assert other.restore_model(model, now=1060)
    assert other.baseline_model.expected_temp == engine.baseline_model.expected_temp
    assert not other.is_open
    assert not other.restore_model({**model, "conductance": float("nan")}, now=1060)
    assert not other.restore_model(model, now=1000 + 31 * 86400)
