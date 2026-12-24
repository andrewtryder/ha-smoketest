from homeassistant.components.sensor import SensorEntity


async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities([DemoSensor(entry.data["value"])])


class DemoSensor(SensorEntity):
    _attr_name = "Smoke Demo"
    _attr_unique_id = "smoke_demo_sensor"
    _attr_should_poll = False

    def __init__(self, value):
        self._attr_native_value = value
