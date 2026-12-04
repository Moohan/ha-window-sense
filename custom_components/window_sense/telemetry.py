"""Home Assistant state conversion shared by live and historical acquisition."""
from __future__ import annotations

import math
from homeassistant.core import State


def numeric_state(state: State | None, kind: str) -> float | None:
    """Convert a reported state to the engine's canonical units."""
    if state is None or state.state in ("unknown", "unavailable"):
        return None
    attributes = state.attributes
    if state.entity_id.startswith("weather."):
        if kind == "temperature":
            raw = attributes.get("temperature")
            unit = attributes.get("temperature_unit")
        elif kind == "humidity":
            raw, unit = attributes.get("humidity"), "%"
        else:
            return None
    else:
        raw, unit = state.state, attributes.get("unit_of_measurement")
    try:
        value = float(raw)
    except (ValueError, TypeError):
        return None
    if not math.isfinite(value):
        return None
    if kind == "temperature":
        if unit == "°F":
            value = (value - 32) * 5 / 9
        elif unit == "K":
            value -= 273.15
        elif unit != "°C":
            return None
        return value if -80 <= value <= 80 else None
    if kind == "humidity":
        return value if 0 <= value <= 100 and unit in ("%", None) else None
    if kind == "co2":
        return value if unit == "ppm" and 250 <= value <= 10000 else None
    if kind == "demand":
        return value / 100 if unit == "%" and 0 <= value <= 100 else None
    return None


def hvac_action(state: State | None) -> str | None:
    if state is None or state.state in ("unknown", "unavailable"):
        return None
    action = state.attributes.get("hvac_action") if state.entity_id.startswith("climate.") else state.state
    return action if action in ("heating", "cooling", "idle", "off") else None


def binary_state(state: State | None) -> bool | None:
    if state is None or state.state not in ("on", "off"):
        return None
    return state.state == "on"
