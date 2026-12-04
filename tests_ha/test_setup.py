"""Test the actual Home Assistant config-entry lifecycle."""
from homeassistant.core import HomeAssistant
from pytest_homeassistant.common import MockConfigEntry

async def test_setup_and_unload(hass: HomeAssistant) -> None:
    hass.states.async_set("sensor.room_temperature", "20", {"unit_of_measurement": "°C"})
    hass.states.async_set("sensor.outdoor_temperature", "41", {"unit_of_measurement": "°F"})
    entry = MockConfigEntry(
        domain="window_sense",
        data={"indoor_temp_sensor": "sensor.room_temperature",
              "outdoor_temp_sensor": "sensor.outdoor_temperature"},
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    coordinator = entry.runtime_data
    assert coordinator.data.features.temp_diff == 15
    assert coordinator.data.readiness == "learning"
    assert await hass.config_entries.async_unload(entry.entry_id)
