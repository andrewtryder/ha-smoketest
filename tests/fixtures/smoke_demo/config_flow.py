from homeassistant import config_entries, data_entry_flow

if hasattr(data_entry_flow, "probatio"):
    import probatio as vol
else:
    import voluptuous as vol


class DemoFlow(config_entries.ConfigFlow, domain="smoke_demo"):
    VERSION = 1

    async def async_step_user(self, user_input=None):
        if user_input is not None:
            return self.async_create_entry(title="Smoke Demo", data=user_input)
        return self.async_show_form(
            step_id="user", data_schema=vol.Schema({vol.Required("value"): vol.Coerce(int)})
        )
