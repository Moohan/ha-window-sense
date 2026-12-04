"""Replay evaluation regressions, including unknown labels and observations."""
from pathlib import Path
from testbed.replay import Prediction, evaluate, load_readings, replay

def row(minute, actual, predicted):
    return Prediction(minute * 60, actual, predicted, None, "")

def test_event_metrics_and_coverage():
    rows = [row(0, False, False), row(1, True, None), row(2, True, True),
            row(3, False, True), row(4, False, False), row(5, False, True),
            row(6, False, False), row(7, None, True), row(8, None, False)]
    metrics = evaluate(rows)
    assert metrics["event_precision"] == 0.5
    assert metrics["event_recall"] == 1
    assert metrics["median_open_latency_seconds"] == 60
    assert metrics["median_close_latency_seconds"] == 60
    assert metrics["false_open_minutes"] == 2
    assert metrics["unscored_predicted_episodes"] == 1
    assert metrics["labelled_time_coverage"] < 1

def test_no_labels_does_not_report_success():
    metrics = evaluate([row(0, None, True), row(1, None, False)])
    assert metrics["event_precision"] is None
    assert metrics["event_recall"] is None
    assert metrics["labelled_time_coverage"] is None

def test_example_fixture_both_models():
    readings = load_readings(Path(__file__).parent / "fixtures/sample_readings.json")
    for model in ("legacy", "rate"):
        predictions = replay(readings, model)
        assert len(predictions) == len(readings)
        assert evaluate(predictions)["actual_opening_episodes"] == 1
