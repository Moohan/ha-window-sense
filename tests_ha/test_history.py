"""Causal alignment of historical state changes."""
from datetime import datetime, timedelta, timezone

from homeassistant.core import State
from custom_components.window_sense.history import merge_history

def observation(entity_id, value, minutes):
    moment = datetime(2026, 1, 1, tzinfo=timezone.utc) + timedelta(minutes=minutes)
    return State(entity_id, str(value), {"unit_of_measurement": "°C"}, last_changed=moment, last_updated=moment)

def test_history_never_uses_future_outdoor_observations():
    roles = {"indoor": "sensor.room", "outdoor": "sensor.outside"}
    history = {
        "sensor.room": [observation("sensor.room", 20, 0), observation("sensor.room", 19, 10), observation("sensor.room", 18, 120)],
        "sensor.outside": [observation("sensor.outside", 5, 5)],
    }
    samples = list(merge_history(history, roles))
    assert len(samples) == 1
    assert samples[0].indoor_temp == 19
    assert samples[0].outdoor_temp == 5
