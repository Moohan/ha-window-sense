"""DataUpdateCoordinator for WindowSense integration."""
import logging
import time
from datetime import timedelta
from typing import Optional, Dict, Any

from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.config_entries import ConfigEntry
from homeassistant.helpers.storage import Store
from homeassistant.helpers.event import async_track_state_change_event

from .engine.const import (
    DOMAIN,
    CONF_INDOOR_TEMP,
    CONF_OUTDOOR_TEMP,
    CONF_INDOOR_HUMIDITY,
    CONF_OUTDOOR_HUMIDITY,
    CONF_REFERENCE_TEMP,
    CONF_HVAC,
    CONF_CO2,
    CONF_OUTDOOR_CO2,
    CONF_OCCUPANCY,
    CONF_NEAR_WINDOW_TEMP,
    CONF_HEATING_DEMAND,
    CONF_GROUND_TRUTH,
    CONF_SHADOW,
    CONF_BOOTSTRAP,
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
from .engine.predictive import PredictiveEngine, PredictiveResult
from .telemetry import numeric_state, hvac_action, binary_state
from .history import async_bootstrap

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

        self.engine_settings = {
            "open_threshold": open_th, "close_threshold": close_th,
            "open_persistence_min": open_pers, "close_persistence_min": close_pers,
            "baseline_learning_rate": learn_rate, "change_point_sensitivity": cp_sens,
        }
        self.engine = WindowInferenceEngine(**self.engine_settings)

        self.indoor_temp_entity = cfg[CONF_INDOOR_TEMP]
        self.outdoor_temp_entity = cfg[CONF_OUTDOOR_TEMP]
        self.indoor_humidity_entity = cfg.get(CONF_INDOOR_HUMIDITY)
        self.outdoor_humidity_entity = cfg.get(CONF_OUTDOOR_HUMIDITY)
        self.reference_temp_entity = cfg.get(CONF_REFERENCE_TEMP)
        self.hvac_entity = cfg.get(CONF_HVAC)
        self.co2_entity = cfg.get(CONF_CO2)
        self.outdoor_co2_entity = cfg.get(CONF_OUTDOOR_CO2)
        self.occupancy_entity = cfg.get(CONF_OCCUPANCY)
        self.near_window_entity = cfg.get(CONF_NEAR_WINDOW_TEMP)
        self.demand_entity = cfg.get(CONF_HEATING_DEMAND)
        self.ground_truth_entity = cfg.get(CONF_GROUND_TRUTH)
        self.shadow_enabled = cfg.get(CONF_SHADOW, False)
        self.bootstrap_enabled = cfg.get(CONF_BOOTSTRAP, False)
        self.predictive = PredictiveEngine()
        self.shadow_result: PredictiveResult | None = None
        self.ground_truth: bool | None = None
        if self.outdoor_temp_entity.startswith("weather.") and not self.outdoor_humidity_entity:
            self.outdoor_humidity_entity = self.outdoor_temp_entity

    async def _async_setup(self) -> None:
        """Restore validated baseline parameters; never restore an old window state."""
        restored = False
        try:
            data = await self.store.async_load()
            if isinstance(data, dict) and data.get("sources") == self._model_sources():
                self.engine.restore_model(data.get("model"), now=time.time())
                if self.shadow_enabled:
                    restored = self.predictive.restore_model(data.get("predictive"), now=time.time())
        except (ValueError, TypeError, OSError):
            _LOGGER.warning("Could not restore Window Sense model; learning again")
        if self.shadow_enabled and self.bootstrap_enabled and not restored:
            model = await async_bootstrap(self)
            if model is not None:
                self.predictive = model

    def _model_sources(self) -> list[str | None]:
        return [self.indoor_temp_entity, self.outdoor_temp_entity,
                self.indoor_humidity_entity, self.outdoor_humidity_entity,
                self.reference_temp_entity, self.hvac_entity, self.co2_entity,
                self.outdoor_co2_entity, self.occupancy_entity, self.near_window_entity,
                self.demand_entity]

    def _stored_data(self) -> dict:
        return {"sources": self._model_sources(),
                "model": self.engine.export_model(),
                "predictive": self.predictive.export_model() if self.shadow_enabled else None}

    async def async_save_model(self) -> None:
        """Save compact learned state on unload."""
        if self.engine.last_reading_time is not None:
            try:
                await self.store.async_save(self._stored_data())
            except OSError:
                _LOGGER.warning("Could not save Window Sense model on unload")

    def async_subscribe(self) -> None:
        """Request a debounced refresh on source changes; polling checks freshness."""
        ids = sorted({entity for entity in self._model_sources() + [self.ground_truth_entity] if entity})

        @callback
        def _source_changed(event) -> None:
            self.hass.async_create_task(self.async_request_refresh())

        self.entry.async_on_unload(async_track_state_change_event(self.hass, ids, _source_changed))

    async def async_reset_models(self) -> None:
        """Discard learned state and restart live learning."""
        self.engine = WindowInferenceEngine(**self.engine_settings)
        self.predictive = PredictiveEngine()
        self.shadow_result = None
        self._last_indoor_report = None
        self._last_saved = 0.0
        await self.store.async_remove()
        await self.async_refresh()

    def _fresh_state(self, entity_id: str | None, now: float, max_age: float):
        if not entity_id:
            return None
        state = self.hass.states.get(entity_id)
        if state is None:
            return None
        stamp = getattr(state, "last_reported", state.last_updated).timestamp()
        return state if -5 <= now - stamp <= max_age else None

    def _read_number(self, entity_id: str | None, *, now: float,
                     max_age: float, temperature: bool = False,
                     humidity: bool = False, kind: str | None = None) -> tuple[float | None, float | None]:
        state = self._fresh_state(entity_id, now, max_age)
        if state is None:
            return None, None
        value = numeric_state(state, kind or ("temperature" if temperature else "humidity" if humidity else "co2"))
        stamp = getattr(state, "last_reported", state.last_updated).timestamp()
        return value, stamp if value is not None else None

    def _get_hvac_state(self) -> str | None:
        # HVAC action is stateful (unchanged action need not re-report).
        return hvac_action(self.hass.states.get(self.hvac_entity)) if self.hvac_entity else None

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
            self.predictive.previous = None
            self.shadow_result = None
            self._last_indoor_report = None
            raise UpdateFailed("Required temperature data missing, invalid or stale")
        self.ground_truth = binary_state(self.hass.states.get(self.ground_truth_entity)) if self.ground_truth_entity else None
        if self._last_indoor_report is not None and stamp <= self._last_indoor_report:
            if self.data is not None:
                return self.data
            raise UpdateFailed("Waiting for a new indoor temperature report")

        action = self._get_hvac_state()
        demand = self._read_number(self.demand_entity, now=now, max_age=900, kind="demand")[0]
        if demand is not None and action == "cooling":
            demand = -demand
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
            hvac_state=action,
            co2=self._read_number(self.co2_entity, now=now, max_age=900, kind="co2")[0],
            outdoor_co2=self._read_number(self.outdoor_co2_entity, now=now, max_age=5400, kind="co2")[0],
            occupancy=binary_state(self.hass.states.get(self.occupancy_entity)) if self.occupancy_entity else None,
            heating_power=demand,
            near_window_temp=self._read_number(self.near_window_entity, now=now, max_age=900, temperature=True)[0],
        )
        try:
            result = self.engine.process_reading(reading)
        except ValueError as err:
            raise UpdateFailed(str(err)) from err
        if self.shadow_enabled:
            self.shadow_result = self.predictive.process_reading(reading)
        self._last_indoor_report = stamp
        if now - self._last_saved >= 600:
            self.store.async_delay_save(self._stored_data, 30)
            self._last_saved = now
        return result
