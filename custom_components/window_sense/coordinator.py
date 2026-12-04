"""DataUpdateCoordinator for WindowSense integration."""
import logging
import math
import time
from datetime import timedelta
from typing import Optional, Dict, Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.config_entries import ConfigEntry
from homeassistant.helpers.storage import Store

from .engine.const import (
    DOMAIN,
    CONF_INDOOR_TEMP,
    CONF_OUTDOOR_TEMP,
    CONF_INDOOR_HUMIDITY,
    CONF_OUTDOOR_HUMIDITY,
    CONF_REFERENCE_TEMP,
    CONF_HVAC,
    CONF_OPEN_THRESHOLD,
    CONF_CLOSE_THRESHOLD,
    CONF_OPEN_PERSISTENCE,
    CONF_CLOSE_PERSISTENCE,
    CONF_BASELINE_LEARNING_RATE,
    CONF_CHANGE_POINT_SENSITIVITY,
    DEFAULT_OPEN_THRESHOLD,
    DEFAULT_CLOSE_THRESHOLD,
    DEFAULT_OPEN_PERSISTENCE,
    DEFAULT_CLOSE_PERSISTENCE,
    DEFAULT_BASELINE_LEARNING_RATE,
    DEFAULT_CHANGE_POINT_SENSITIVITY,
)
from .engine.features import SensorReading
from .engine.inference import WindowInferenceEngine, WindowState

_LOGGER = logging.getLogger(__name__)


class WindowSenseCoordinator(DataUpdateCoordinator[WindowState]):
    """Coordinates sensor data acquisition and runs the WindowSense inference engine."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=f"{DOMAIN}_{entry.title}",
            update_interval=timedelta(seconds=60),
        )
        self.entry = entry
        self.store = Store(hass, 1, f"{DOMAIN}.{entry.entry_id}")
        self._last_indoor_report: float | None = None
        self._last_saved: float = 0.0

        # Extract config values
        cfg = entry.data
        opts = entry.options

        open_th = opts.get(CONF_OPEN_THRESHOLD, cfg.get(CONF_OPEN_THRESHOLD, DEFAULT_OPEN_THRESHOLD))
        close_th = opts.get(CONF_CLOSE_THRESHOLD, cfg.get(CONF_CLOSE_THRESHOLD, DEFAULT_CLOSE_THRESHOLD))
        open_pers = opts.get(CONF_OPEN_PERSISTENCE, cfg.get(CONF_OPEN_PERSISTENCE, DEFAULT_OPEN_PERSISTENCE))
        close_pers = opts.get(CONF_CLOSE_PERSISTENCE, cfg.get(CONF_CLOSE_PERSISTENCE, DEFAULT_CLOSE_PERSISTENCE))
        learn_rate = opts.get(CONF_BASELINE_LEARNING_RATE, cfg.get(CONF_BASELINE_LEARNING_RATE, DEFAULT_BASELINE_LEARNING_RATE))
        cp_sens = opts.get(CONF_CHANGE_POINT_SENSITIVITY, cfg.get(CONF_CHANGE_POINT_SENSITIVITY, DEFAULT_CHANGE_POINT_SENSITIVITY))

        self.engine = WindowInferenceEngine(
            open_threshold=open_th,
            close_threshold=close_th,
            open_persistence_min=open_pers,
            close_persistence_min=close_pers,
            baseline_learning_rate=learn_rate,
            change_point_sensitivity=cp_sens,
        )

        self.indoor_temp_entity = cfg[CONF_INDOOR_TEMP]
        self.outdoor_temp_entity = cfg[CONF_OUTDOOR_TEMP]
        self.indoor_humidity_entity = cfg.get(CONF_INDOOR_HUMIDITY)
        self.outdoor_humidity_entity = cfg.get(CONF_OUTDOOR_HUMIDITY)
        self.reference_temp_entity = cfg.get(CONF_REFERENCE_TEMP)
        self.hvac_entity = cfg.get(CONF_HVAC)

    async def _async_setup(self) -> None:
        """Restore validated baseline parameters; never restore an old window state."""
        try:
            data = await self.store.async_load()
            if data and data.get("sources") == self._model_sources():
                self.engine.restore_model(data.get("model"), now=time.time())
        except (ValueError, TypeError, OSError):
            _LOGGER.warning("Could not restore Window Sense model; learning again")

    def _model_sources(self) -> list[str | None]:
        return [self.indoor_temp_entity, self.outdoor_temp_entity,
                self.indoor_humidity_entity, self.outdoor_humidity_entity,
                self.reference_temp_entity, self.hvac_entity]

    def _stored_data(self) -> dict:
        return {"sources": self._model_sources(),
                "model": self.engine.export_model()}

    async def async_save_model(self) -> None:
        """Save compact learned state on unload."""
        if self.engine.last_reading_time is not None:
            await self.store.async_save(self._stored_data())

    def _read_number(self, entity_id: str | None, *, now: float,
                     max_age: float, temperature: bool = False,
                     humidity: bool = False) -> tuple[float | None, float | None]:
        if not entity_id:
            return None, None
        state = self.hass.states.get(entity_id)
        if state is None:
            return None, None
        stamp = getattr(state, "last_reported", state.last_updated).timestamp()
        if now - stamp > max_age or stamp > now + 5:
            return None, None
        try:
            value = float(state.state)
        except (ValueError, TypeError):
            return None, None
        if not math.isfinite(value):
            return None, None
        if temperature:
            unit = state.attributes.get("unit_of_measurement")
            if unit == "°F":
                value = (value - 32) * 5 / 9
            elif unit == "K":
                value -= 273.15
            elif unit != "°C":
                return None, None
            if not -80 <= value <= 80:
                return None, None
        if humidity and not 0 <= value <= 100:
            return None, None
        return value, stamp

    def _get_hvac_state(self) -> str | None:
        if not self.hvac_entity:
            return None
        state = self.hass.states.get(self.hvac_entity)
        if state is None or state.state in ("unknown", "unavailable"):
            return None
        if self.hvac_entity.startswith("climate."):
            action = state.attributes.get("hvac_action")
        else:
            action = state.state
        return action if action in ("heating", "cooling", "idle", "off") else None

    async def _async_update_data(self) -> WindowState:
        """Evaluate new measurements, preserving source report times."""
        now = time.time()
        indoor, stamp = self._read_number(
            self.indoor_temp_entity, now=now, max_age=900, temperature=True
        )
        outdoor, _ = self._read_number(
            self.outdoor_temp_entity, now=now, max_age=5400, temperature=True
        )
        if indoor is None or outdoor is None or stamp is None:
            self.engine.invalidate_observations()
            self._last_indoor_report = None
            raise UpdateFailed("Required temperature data missing, invalid or stale")
        if self._last_indoor_report is not None and stamp <= self._last_indoor_report:
            if self.data is not None:
                return self.data
            raise UpdateFailed("Waiting for a new indoor temperature report")

        reading = SensorReading(
            timestamp=stamp,
            indoor_temp=indoor,
            outdoor_temp=outdoor,
            indoor_humidity=self._read_number(
                self.indoor_humidity_entity, now=now, max_age=900, humidity=True
            )[0],
            outdoor_humidity=self._read_number(
                self.outdoor_humidity_entity, now=now, max_age=5400, humidity=True
            )[0],
            reference_temp=self._read_number(
                self.reference_temp_entity, now=now, max_age=900, temperature=True
            )[0],
            hvac_state=self._get_hvac_state(),
        )
        try:
            result = self.engine.process_reading(reading)
        except ValueError as err:
            raise UpdateFailed(str(err)) from err
        self._last_indoor_report = stamp
        if now - self._last_saved >= 600:
            self.store.async_delay_save(self._stored_data, 30)
            self._last_saved = now
        return result
