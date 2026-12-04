"""Reset Window Sense learning after changes to room or sensor placement."""
from homeassistant.components.button import ButtonEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity import EntityCategory
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .engine.const import DOMAIN
from .coordinator import WindowSenseCoordinator


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback) -> None:
    async_add_entities([ResetModelButton(entry.runtime_data, entry)])


class ResetModelButton(ButtonEntity):
    _attr_has_entity_name = True
    _attr_name = "Reset learning"
    _attr_icon = "mdi:restart"
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, coordinator: WindowSenseCoordinator, entry: ConfigEntry) -> None:
        self.coordinator = coordinator
        self._attr_unique_id = f"{entry.entry_id}_reset_learning"
        self._attr_device_info = {"identifiers": {(DOMAIN, entry.entry_id)}, "name": entry.title}

    async def async_press(self) -> None:
        await self.coordinator.async_reset_models()
