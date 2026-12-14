"""Home Assistant UI setup, rediscovery, reauthentication and policy selection."""

from __future__ import annotations

import hashlib
from importlib.util import find_spec
from typing import TYPE_CHECKING, override

from homeassistant import config_entries
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .api import Account, AuthError, CloudError
from .const import DOMAIN, POLICIES
from .inventory import discover, homes

if TYPE_CHECKING:
    from homeassistant.config_entries import ConfigEntry, ConfigFlowResult

    from .models import RawRecord

if TYPE_CHECKING or find_spec("probatio") is not None:
    import probatio as vol
else:
    import voluptuous as vol

PASSWORD = vol.Secret("password") if hasattr(vol, "Secret") else "password"


class OasisFlow(config_entries.ConfigFlow, domain=DOMAIN):
    VERSION = 1
    previous: ConfigEntry | None = None
    found: dict[str, RawRecord]
    nodes: list[RawRecord]
    login: dict[str, str | None]

    @staticmethod
    @override
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> Options:
        return Options()

    async def async_step_reauth(self, entry_data: RawRecord) -> ConfigFlowResult:
        self.previous = self._get_reauth_entry()
        return await self.async_step_user()

    async def async_step_reconfigure(
        self, user_input: RawRecord | None = None
    ) -> ConfigFlowResult:
        self.previous = self._get_reconfigure_entry()
        return await self.async_step_user(user_input)

    @override
    async def async_step_user(
        self, user_input: RawRecord | None = None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            email = user_input["email"].strip()
            api = Account(async_get_clientsession(self.hass), email)
            try:
                await api.login(user_input["password"])
                choices = homes(await api.groups())
                if not choices:
                    return self.async_abort(reason="no_home")
                nodes = await api.nodes()
                self.found = choices
                self.nodes = nodes
                self.login = {"email": email, "refresh": api.refresh}
                if self.previous:
                    selected = self.previous.data["inventory"]["home"]
                    if selected not in choices:
                        return self.async_abort(reason="wrong_home")
                    return await self.finish(selected)
                if len(choices) == 1:
                    return await self.finish(next(iter(choices)))
                return await self.async_step_home()
            except AuthError:
                errors["base"] = "invalid_auth"
            except CloudError:
                errors["base"] = "cannot_connect"
            except (TypeError, ValueError, KeyError, AttributeError):
                errors["base"] = "invalid_inventory"
        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema(
                {vol.Required("email"): str, vol.Required(PASSWORD): str}
            ),
            errors=errors,
        )

    async def async_step_home(
        self, user_input: RawRecord | None = None
    ) -> ConfigFlowResult:
        if user_input is not None:
            return await self.finish(user_input["home"])
        return self.async_show_form(
            step_id="home",
            data_schema=vol.Schema(
                {
                    vol.Required("home"): vol.In(
                        {
                            k: g.get("group_name") or "Oasis"
                            for k, g in self.found.items()
                        }
                    )
                }
            ),
        )

    async def finish(self, selected: str) -> ConfigFlowResult:
        try:
            inventory = discover(self.found[selected], self.nodes)
        except (KeyError, ValueError, TypeError, AttributeError):
            return self.async_abort(reason="invalid_inventory")
        data = {**self.login, "inventory": inventory}
        if self.previous:
            reason = (
                "reauth_successful"
                if self.source == "reauth"
                else "reconfigure_successful"
            )
            return self.async_update_reload_and_abort(
                self.previous, data=data, reason=reason
            )
        await self.async_set_unique_id(hashlib.sha256(selected.encode()).hexdigest())
        self._abort_if_unique_id_configured()
        return self.async_create_entry(
            title=self.found[selected].get("group_name") or "Oasis", data=data
        )


class Options(config_entries.OptionsFlow):
    async def async_step_init(
        self, user_input: RawRecord | None = None
    ) -> ConfigFlowResult:
        if user_input is not None:
            return self.async_create_entry(title="", data=user_input)
        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema(
                {
                    vol.Required(
                        "policy",
                        default=self.config_entry.options.get("policy", "fallback"),
                    ): vol.In(POLICIES)
                }
            ),
        )
