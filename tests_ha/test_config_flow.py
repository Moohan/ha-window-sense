"""Exercise actual user config flow validation."""
from homeassistant.core import HomeAssistant
from homeassistant import config_entries

async def test_user_flow_validates_distinct_temperature_sources(hass: HomeAssistant) -> None:
    hass.states.async_set("sensor.room", "20", {"unit_of_measurement": "°C"})
    hass.states.async_set("sensor.outside", "5", {"unit_of_measurement": "°C"})
    result = await hass.config_entries.flow.async_init("window_sense", context={"source": config_entries.SOURCE_USER})
    data = {"name": "Bedroom", "indoor_temp_sensor": "sensor.room", "outdoor_temp_sensor": "sensor.room"}
    result = await hass.config_entries.flow.async_configure(result["flow_id"], data)
    assert result["errors"]["base"] == "duplicate_sources"
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {**data, "outdoor_temp_sensor": "sensor.outside"})
    assert result["type"] == "create_entry"
    assert result["title"] == "Bedroom"
    await hass.async_block_till_done()
    await hass.config_entries.async_unload(result["result"].entry_id)
