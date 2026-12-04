"""Binary sensor platform for WindowSense."""
import logging
from typing import Any, Dict, Optional

from homeassistant.components.binary_sensor import (
    BinarySensorEntity,
    BinarySensorDeviceClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .engine.const import DOMAIN
from .coordinator import WindowSenseCoordinator

_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Sets up WindowSense binary sensor from a config entry."""
    coordinator: WindowSenseCoordinator = hass.data[DOMAIN][entry.entry_id]
    async_add_entities([WindowSenseBinarySensor(coordinator, entry)])


class WindowSenseBinarySensor(CoordinatorEntity[WindowSenseCoordinator], BinarySensorEntity):
    """Binary sensor representing the inferred open/closed state of a window."""

    _attr_has_entity_name = True
    _attr_device_class = BinarySensorDeviceClass.WINDOW

    def __init__(self, coordinator: WindowSenseCoordinator, entry: ConfigEntry) -> None:
        super().__init__(coordinator)
        self._entry = entry
        self._attr_name = "Window State"
        self._attr_unique_id = f"{entry.entry_id}_window_state"
        self._attr_device_info = {
            "identifiers": {(DOMAIN, entry.entry_id)},
            "name": entry.title or "Window Sense",
            "manufacturer": "WindowSense Community",
            "model": "Thermodynamic Statistical Inference",
            "sw_version": "1.0.0",
        }

    @property
    def is_on(self) -> Optional[bool]:
        """Returns True if the window is inferred to be open."""
        if self.coordinator.data is None or self.coordinator.data.readiness != "ready":
            return None
        if abs(self.coordinator.data.temperature_diff) < self.coordinator.engine.min_gradient:
            return None
        return self.coordinator.data.is_open

    @property
    def extra_state_attributes(self) -> Dict[str, Any]:
        """Exposes detailed diagnostic attributes for Home Assistant dashboards and automations."""
        data = self.coordinator.data
        if not data:
            return {}

        return {"model_readiness": data.readiness, "primary_reason": data.primary_reason}
