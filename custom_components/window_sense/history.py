"""Bounded, conservative bootstrap from recorded sensor state changes."""
from __future__ import annotations

from collections.abc import Iterable, Mapping
from datetime import datetime, timedelta
from functools import partial
import logging
from typing import TYPE_CHECKING

from homeassistant.core import HomeAssistant, State
from homeassistant.util import dt as dt_util

from .engine.features import SensorReading
from .engine.predictive import PredictiveEngine
from .telemetry import numeric_state, binary_state, hvac_action

if TYPE_CHECKING:
    from .coordinator import WindowSenseCoordinator

_LOGGER = logging.getLogger(__name__)
DAYS = 7
MAX_STATES_PER_ENTITY = 5000


def merge_history(history: Mapping[str, list[State]], roles: Mapping[str, str | None]) -> Iterable[SensorReading]:
    """Align historical state changes causally; never interpolate or fabricate reports.

    Recorder history does not guarantee evidence of unchanged sensor reports.
    Require recent actual recorded observations, and skip gaps. No labels are
    supplied to the inference engine.
    """
    events = sorted(
        (state for states in history.values() for state in states),
        key=lambda state: state.last_updated,
    )
    recent: dict[str, State] = {}
    index = 0
    while index < len(events):
        moment = events[index].last_updated
        changed = set()
        while index < len(events) and events[index].last_updated == moment:
            state = events[index]
            recent[state.entity_id] = state
            changed.add(state.entity_id)
            index += 1
        if roles.get("indoor") not in changed:
            continue

        def value(role: str, kind: str, max_age: float) -> float | None:
            entity = roles.get(role)
            state = recent.get(entity) if entity else None
            if state is None or not 0 <= (moment-state.last_updated).total_seconds() <= max_age:
                return None
            return numeric_state(state, kind)

        def state_for(role: str) -> State | None:
            entity = roles.get(role)
            return recent.get(entity) if entity else None

        indoor = value("indoor", "temperature", 900)
        outdoor = value("outdoor", "temperature", 5400)
        if indoor is None or outdoor is None:
            continue
        action = hvac_action(state_for("hvac"))
        demand = value("demand", "demand", 900)
        if demand is not None and action == "cooling":
            demand = -demand
        yield SensorReading(
            timestamp=moment.timestamp(),
            indoor_temp=indoor,
            outdoor_temp=outdoor,
            indoor_humidity=value("humidity", "humidity", 900),
            outdoor_humidity=value("outdoor_humidity", "humidity", 5400),
            reference_temp=value("reference", "temperature", 900),
            hvac_state=action,
            co2=value("co2", "co2", 900),
            outdoor_co2=value("outdoor_co2", "co2", 5400),
            occupancy=binary_state(state_for("occupancy")),
            heating_power=demand,
            near_window_temp=value("near_window", "temperature", 900),
        )


def _fetch_history(hass: HomeAssistant, entity_ids: list[str], start: datetime, end: datetime) -> dict[str, list[State]]:
    """Fetch bounded real recorded changes in the Recorder executor."""
    from homeassistant.components.recorder.history import state_changes_during_period

    result = {}
    for entity_id in entity_ids:
        states = state_changes_during_period(
            hass, start, end, entity_id,
            no_attributes=False, limit=MAX_STATES_PER_ENTITY + 1,
            include_start_time_state=False,
        ).get(entity_id, [])
        # Avoid fitting from a silently truncated historical stream.
        if len(states) <= MAX_STATES_PER_ENTITY:
            result[entity_id] = states
    return result


def _fit(history: dict[str, list[State]], roles: dict[str, str | None]) -> PredictiveEngine:
    model = PredictiveEngine()
    for reading in merge_history(history, roles):
        model.process_reading(reading)
    # Historical inference must never carry an old window decision into live operation.
    model.previous = None
    model.probability = 0.05
    return model


async def async_bootstrap(coordinator: WindowSenseCoordinator) -> PredictiveEngine | None:
    """Learn a new candidate model if Recorder and sufficient data are available."""
    hass = coordinator.hass
    if "recorder" not in hass.config.components:
        return None
    from homeassistant.components.recorder import get_instance

    roles = {
        "indoor": coordinator.indoor_temp_entity,
        "outdoor": coordinator.outdoor_temp_entity,
        "humidity": coordinator.indoor_humidity_entity,
        "outdoor_humidity": coordinator.outdoor_humidity_entity,
        "reference": coordinator.reference_temp_entity,
        "hvac": coordinator.hvac_entity,
        "co2": coordinator.co2_entity,
        "outdoor_co2": coordinator.outdoor_co2_entity,
        "occupancy": coordinator.occupancy_entity,
        "near_window": coordinator.near_window_entity,
        "demand": coordinator.demand_entity,
    }
    entity_ids = sorted({entity for entity in roles.values() if entity})
    end = dt_util.utcnow()
    try:
        history = await get_instance(hass).async_add_executor_job(
            partial(_fetch_history, hass, entity_ids, end-timedelta(days=DAYS), end)
        )
        model = await hass.async_add_executor_job(_fit, history, roles)
    except Exception:
        _LOGGER.debug("Window Sense historical bootstrap unavailable; continuing live learning", exc_info=True)
        return None
    return model if model.thermal.trusted_samples else None
