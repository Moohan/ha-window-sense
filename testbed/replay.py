"""Replay chronological sensor observations and evaluate labelled opening events.

Run from the repository root: python -m testbed.replay --file path.csv
Labels are for evaluation only, never passed to the engine.
"""
from __future__ import annotations

import argparse
import csv
from dataclasses import asdict, dataclass
from datetime import datetime
import json
import math
from pathlib import Path
import statistics
import sys
from typing import Callable, Iterable

# Import the exact engine shipped inside the custom component, without HA.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "custom_components/window_sense"))
from engine.features import SensorReading
from engine.inference import WindowInferenceEngine
from engine.predictive import PredictiveEngine

MAX_GAP = 900.0


@dataclass(frozen=True)
class LabelledReading:
    reading: SensorReading
    actual_open: bool | None


@dataclass(frozen=True)
class Prediction:
    timestamp: float
    actual_open: bool | None
    predicted_open: bool | None
    score: float | None
    reason: str


def parse_timestamp(item: dict) -> float:
    """Accept epoch seconds, timezone-aware ISO 8601 or relative minutes."""
    value = item.get("timestamp")
    if value is None or value == "":
        value = float(item["time_min"]) * 60
    try:
        stamp = float(value)
    except (ValueError, TypeError):
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        if dt.tzinfo is None:
            raise ValueError("ISO timestamps must include a time zone")
        stamp = dt.timestamp()
    if not math.isfinite(stamp):
        raise ValueError("Non-finite timestamp")
    return stamp


def number(item: dict, key: str, *, required: bool = False) -> float | None:
    value = item.get(key)
    if value is None or value == "":
        if required:
            raise ValueError(f"Missing required field {key}")
        return None
    result = float(value)
    if not math.isfinite(result):
        raise ValueError(f"Invalid {key}")
    return result


def label(value: object) -> bool | None:
    if value is None or str(value).lower() in ("", "unknown", "none", "null"):
        return None
    if str(value).lower() in ("true", "1", "open", "on"):
        return True
    if str(value).lower() in ("false", "0", "closed", "off"):
        return False
    raise ValueError(f"Invalid window label: {value!r}")


def load_readings(path: Path) -> list[LabelledReading]:
    """Reject invalid/duplicate/out-of-order readings rather than silently reordering."""
    with path.open(encoding="utf-8", newline="") as stream:
        if path.suffix.lower() == ".csv":
            items = list(csv.DictReader(stream))
        else:
            items = json.load(stream)
    if not isinstance(items, list):
        raise ValueError("Expected an array of observations")
    result = []
    for item in items:
        stamp = parse_timestamp(item)
        if result and stamp <= result[-1].reading.timestamp:
            raise ValueError("Readings must have strictly increasing timestamps")
        reading = SensorReading(
            timestamp=stamp,
            indoor_temp=number(item, "indoor_temp", required=True),
            outdoor_temp=number(item, "outdoor_temp", required=True),
            indoor_humidity=number(item, "indoor_rh"),
            outdoor_humidity=number(item, "outdoor_rh"),
            reference_temp=number(item, "ref_temp"),
            hvac_state=item.get("hvac") or None,
            co2=number(item, "co2"),
            outdoor_co2=number(item, "outdoor_co2"),
            occupancy=label(item.get("occupancy")),
            pressure_hpa=number(item, "pressure_hpa"),
            heating_power=number(item, "heating_power"),
            near_window_temp=number(item, "near_window_temp"),
        )
        result.append(LabelledReading(reading, label(item.get("actual_open"))))
    return result


class RateComparator:
    """Simple directional temperature-rate comparator (not a production model)."""

    def __init__(self) -> None:
        self.previous: SensorReading | None = None

    def process_reading(self, reading: SensorReading) -> tuple[bool | None, float | None, str]:
        previous, self.previous = self.previous, reading
        if previous is None or not 0 < reading.timestamp - previous.timestamp <= MAX_GAP:
            return None, None, "Insufficient recent observations"
        gradient = previous.outdoor_temp - previous.indoor_temp
        if abs(gradient) < 2:
            return None, None, "Insufficient thermal contrast"
        rate = (reading.indoor_temp - previous.indoor_temp) * 3600 / (reading.timestamp - previous.timestamp)
        directed_rate = math.copysign(1, gradient) * rate
        return directed_rate >= 2, min(1.0, max(0.0, directed_rate / 2)), "Directional rate threshold"


def replay(readings: Iterable[LabelledReading], model: str = "legacy") -> list[Prediction]:
    engines = {"legacy": WindowInferenceEngine, "rate": RateComparator, "predictive": PredictiveEngine}
    engine = engines[model]()
    results = []
    for sample in readings:
        state = engine.process_reading(sample.reading)
        if model == "legacy":
            predicted = state.is_open if state.readiness == "ready" and abs(state.temperature_diff) >= engine.min_gradient else None
            score, reason = state.confidence if predicted is not None else None, state.primary_reason
        elif model == "predictive":
            predicted, score, reason = state.is_open, state.score, state.reason
        else:
            predicted, score, reason = state
        results.append(Prediction(sample.reading.timestamp, sample.actual_open, predicted, score, reason))
    return results


def episodes(rows: list[Prediction], field: str) -> list[tuple[int, int]]:
    """Contiguous true samples; unknown, false and long gaps break episodes."""
    result = []
    start = None
    for index, row in enumerate(rows):
        if start is not None and (getattr(row, field) is not True
                or row.timestamp - rows[index - 1].timestamp > MAX_GAP):
            result.append((start, index - 1))
            start = None
        if start is None and getattr(row, field) is True:
            start = index
    if start is not None:
        result.append((start, len(rows) - 1))
    return result


def evaluate(rows: list[Prediction]) -> dict:
    """Match opening episodes one-to-one; exclude unlabelled spans from scoring.

    Latency is resolution-limited: labels represent observed transition times.
    Closure latency is measured only after an observed actual open-to-closed
    transition; an unknown prediction is not a successful closure.
    """
    actual = episodes(rows, "actual_open")
    predicted = episodes(rows, "predicted_open")
    matches = []
    matched_predictions = set()
    opening_latencies = []
    closure_latencies = []
    closure_misses = 0
    for a_start, a_end in actual:
        candidates = [
            (index, p_start, p_end)
            for index, (p_start, p_end) in enumerate(predicted)
            if index not in matched_predictions and max(a_start, p_start) <= min(a_end, p_end)
        ]
        if candidates:
            index, p_start, _ = min(candidates, key=lambda event: event[1])
            matched_predictions.add(index)
            matches.append((a_start, a_end))
            if a_start > 0 and rows[a_start - 1].actual_open is False and rows[a_start].timestamp - rows[a_start - 1].timestamp <= MAX_GAP:
                opening_latencies.append(rows[max(a_start, p_start)].timestamp - rows[a_start].timestamp)
        end = a_end + 1
        if end < len(rows) and rows[end].actual_open is False and rows[end].timestamp - rows[a_end].timestamp <= MAX_GAP:
            cursor = end
            closed = False
            while cursor < len(rows) and rows[cursor].actual_open is False:
                if cursor > end and rows[cursor].timestamp - rows[cursor-1].timestamp > MAX_GAP:
                    break
                if rows[cursor].predicted_open is False:
                    closure_latencies.append(rows[cursor].timestamp - rows[end].timestamp)
                    closed = True
                    break
                cursor += 1
            if not closed:
                closure_misses += 1
    false_events = 0
    unscored_events = 0
    for index, (start, end) in enumerate(predicted):
        if index in matched_predictions:
            continue
        labels = [rows[i].actual_open for i in range(start, end + 1)]
        if any(value is not None for value in labels):
            false_events += 1
        else:
            unscored_events += 1
    labelled_seconds = covered_seconds = false_open_seconds = closed_seconds = 0.0
    for previous, current in zip(rows, rows[1:]):
        dt = current.timestamp - previous.timestamp
        if not 0 < dt <= MAX_GAP or previous.actual_open is None:
            continue
        labelled_seconds += dt
        if previous.predicted_open is not None:
            covered_seconds += dt
        if previous.actual_open is False:
            closed_seconds += dt
            if previous.predicted_open is True:
                false_open_seconds += dt
    tp = len(matches)
    ratio = lambda a, b: a / b if b else None
    return {
        "actual_opening_episodes": len(actual),
        "matched_opening_episodes": tp,
        "missed_opening_episodes": len(actual) - tp,
        "false_opening_episodes": false_events,
        "unscored_predicted_episodes": unscored_events,
        "event_precision": ratio(tp, tp + false_events),
        "event_recall": ratio(tp, len(actual)),
        "median_open_latency_seconds": statistics.median(opening_latencies) if opening_latencies else None,
        "median_close_latency_seconds": statistics.median(closure_latencies) if closure_latencies else None,
        "missed_observed_closures": closure_misses,
        "labelled_hours": labelled_seconds / 3600,
        "labelled_time_coverage": ratio(covered_seconds, labelled_seconds),
        "false_open_minutes": false_open_seconds / 60,
        "false_open_events_per_labelled_closed_day": ratio(false_events * 86400, closed_seconds),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--file", type=Path, default=Path(__file__).resolve().parents[1] / "tests/fixtures/sample_readings.json")
    parser.add_argument("--model", choices=("legacy", "rate", "predictive", "all"), default="all")
    parser.add_argument("--output", type=Path, help="Write complete JSON predictions and metrics")
    args = parser.parse_args()
    readings = load_readings(args.file)
    models = ("legacy", "rate", "predictive") if args.model == "all" else (args.model,)
    report = {}
    for model in models:
        predictions = replay(readings, model)
        report[model] = {"metrics": evaluate(predictions), "predictions": [asdict(p) for p in predictions]}
    print(json.dumps({key: value["metrics"] for key, value in report.items()}, indent=2, allow_nan=False))
    if args.output:
        args.output.write_text(json.dumps(report, indent=2, allow_nan=False) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
