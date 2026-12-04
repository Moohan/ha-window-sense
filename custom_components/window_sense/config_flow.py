"""Configure or reconfigure a Window Sense room."""
from __future__ import annotations

from typing import Any

import voluptuous as vol
from homeassistant import config_entries
from homeassistant.helpers import selector

from .engine.const import (
    DOMAIN, CONF_NAME, CONF_INDOOR_TEMP, CONF_OUTDOOR_TEMP,
    CONF_INDOOR_HUMIDITY, CONF_OUTDOOR_HUMIDITY, CONF_REFERENCE_TEMP,
    CONF_HVAC, CONF_CO2, CONF_OUTDOOR_CO2, CONF_OCCUPANCY, CONF_NEAR_WINDOW_TEMP,
    CONF_HEATING_DEMAND, CONF_GROUND_TRUTH, CONF_SHADOW, CONF_BOOTSTRAP,
)
from .telemetry import numeric_state

TEMPERATURE_KEYS = (CONF_INDOOR_TEMP, CONF_OUTDOOR_TEMP, CONF_REFERENCE_TEMP, CONF_NEAR_WINDOW_TEMP)
OPTIONAL_FIELDS = {
    CONF_INDOOR_HUMIDITY: ("sensor", "humidity"),
    CONF_OUTDOOR_HUMIDITY: ("sensor", "humidity"),
    CONF_REFERENCE_TEMP: ("sensor", "temperature"),
    CONF_HVAC: (["climate", "sensor"], None),
    CONF_CO2: ("sensor", "carbon_dioxide"),
    CONF_OUTDOOR_CO2: ("sensor", "carbon_dioxide"),
    CONF_OCCUPANCY: ("binary_sensor", None),
    CONF_NEAR_WINDOW_TEMP: ("sensor", "temperature"),
    CONF_HEATING_DEMAND: (["sensor", "number"], None),
    CONF_GROUND_TRUTH: ("binary_sensor", None),
}


def entity_selector(domain, device_class=None):
    kwargs = {"domain": domain}
    if device_class:
        kwargs["device_class"] = device_class
    return selector.EntitySelector(selector.EntitySelectorConfig(**kwargs))


def schema(values: dict[str, Any]) -> vol.Schema:
    fields = {
        vol.Required(CONF_NAME, default=values.get(CONF_NAME, "Window Sense")): selector.TextSelector(),
        vol.Required(CONF_INDOOR_TEMP, description={"suggested_value": values.get(CONF_INDOOR_TEMP)}): entity_selector("sensor", "temperature"),
        vol.Required(CONF_OUTDOOR_TEMP, description={"suggested_value": values.get(CONF_OUTDOOR_TEMP)}): entity_selector(["sensor", "weather"]),
    }
    for key, (domain, device_class) in OPTIONAL_FIELDS.items():
        marker = vol.Optional(key, description={"suggested_value": values[key]}) if values.get(key) else vol.Optional(key)
        fields[marker] = entity_selector(domain, device_class)
    fields[vol.Optional(CONF_SHADOW, default=values.get(CONF_SHADOW, False))] = selector.BooleanSelector()
    fields[vol.Optional(CONF_BOOTSTRAP, default=values.get(CONF_BOOTSTRAP, False))] = selector.BooleanSelector()
    return vol.Schema(fields)


class WindowSenseConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """One helper per named room; optional channels improve the experiment."""

    VERSION = 1

    def _validate(self, data: dict, excluded_entry_id: str | None = None) -> dict:
        errors = {}
        if not data.get(CONF_NAME, "").strip():
            errors[CONF_NAME] = "invalid_name"
        for key in (CONF_INDOOR_TEMP, CONF_OUTDOOR_TEMP):
            if numeric_state(self.hass.states.get(data[key]), "temperature") is None:
                errors[key] = "invalid_temperature"
        ids = [data[key] for key in TEMPERATURE_KEYS if data.get(key)]
        if len(ids) != len(set(ids)):
            errors["base"] = "duplicate_sources"
        for entry in self._async_current_entries():
            if entry.entry_id != excluded_entry_id and entry.data.get(CONF_INDOOR_TEMP) == data[CONF_INDOOR_TEMP]:
                errors["base"] = "already_configured"
        return errors

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> config_entries.ConfigFlowResult:
        errors = {}
        if user_input is not None:
            errors = self._validate(user_input)
            if not errors:
                return self.async_create_entry(title=user_input[CONF_NAME].strip(), data=user_input)
        return self.async_show_form(step_id="user", data_schema=schema(user_input or {}), errors=errors)

    async def async_step_reconfigure(self, user_input: dict[str, Any] | None = None) -> config_entries.ConfigFlowResult:
        entry = self._get_reconfigure_entry()
        errors = {}
        if user_input is not None:
            errors = self._validate(user_input, entry.entry_id)
            if not errors:
                return self.async_update_reload_and_abort(entry, data=user_input, title=user_input[CONF_NAME].strip())
        return self.async_show_form(
            step_id="reconfigure",
            data_schema=schema(user_input or {**entry.data, CONF_NAME: entry.title}),
            errors=errors,
        )
