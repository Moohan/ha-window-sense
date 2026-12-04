"""Verify history alignment without a Home Assistant server."""
from testbed.export_history import align, timestamp


def state(entity, stamp, raw, unit=None):
    return {
        "entity_id": entity, "last_updated": stamp, "state": raw,
        "attributes": {"unit_of_measurement": unit},
    }


def test_align_causal_and_fresh():
    mapping = {"indoor_temp": "sensor.room", "outdoor_temp": "sensor.out",
               "actual_open": "binary_sensor.contact"}
    day = "2026-01-01T"
    groups = [[
        state("sensor.room", day + "00:00:00+00:00", "20", "°C"),
        state("sensor.room", day + "00:05:00+00:00", "19", "°C"),
        state("sensor.room", day + "03:00:00+00:00", "18", "°C"),
    ], [
        state("sensor.out", day + "00:02:00+00:00", "50", "°F"),
    ], [
        state("binary_sensor.contact", day + "00:04:00+00:00", "on"),
    ]]
    rows = align(groups, mapping, timestamp(day + "00:00:00+00:00"),
                 timestamp(day + "04:00:00+00:00"))
    assert len(rows) == 1
    assert rows[0]["outdoor_temp"] == 10
    assert rows[0]["actual_open"] is True
    assert rows[0]["indoor_temp"] == 19
    assert "entity_id" not in rows[0]
