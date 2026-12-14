"""Oasis Mesh. Load the cached home even when RainMaker is unavailable."""

import asyncio
import logging
import time
from datetime import timedelta

from homeassistant.const import Platform
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator

from .api import Account, AuthError, CloudError
from .const import DOMAIN
from .inventory import node_id
from .transport import Link, LinkError

PLATFORMS = [Platform.LIGHT]
_LOGGER = logging.getLogger(__name__)


class Hub(DataUpdateCoordinator):
    def __init__(self, hass, entry):
        super().__init__(
            hass,
            _LOGGER,
            name=DOMAIN,
            config_entry=entry,
            update_interval=timedelta(seconds=45),
        )
        self.entry = entry
        self.inventory = entry.data["inventory"]
        self.link = Link(hass, self.inventory)
        self.lock = asyncio.Lock()
        self.data = {}
        self.sent = {}
        self.policy = entry.options.get("policy", "fallback")
        self.expired = False

        def refresh(token):
            hass.config_entries.async_update_entry(
                entry, data={**entry.data, "refresh": token}
            )

        self.api = Account(
            async_get_clientsession(hass),
            entry.data["email"],
            entry.data["refresh"],
            refresh,
        )

    def reauth(self):
        if not self.expired:
            self.expired = True
            self.entry.async_start_reauth(self.hass)

    async def _async_update_data(self):
        if self.policy == "local" or self.expired:
            return {}
        started = time.monotonic()
        try:
            nodes = {node_id(n): n for n in await self.api.nodes()}
        except AuthError:
            self.reauth()
            return {}
        except CloudError:
            return {}
        updates = {}
        for lamp in self.inventory["lights"]:
            node = nodes.get(lamp.get("node"))
            if not node or started - self.sent.get(lamp["uid"], -100) < 20:
                continue
            connectivity = (node.get("status") or {}).get("connectivity") or {}
            if connectivity.get("connected") is False:
                continue
            params = (node.get("params") or {}).get(lamp["device"]) or {}
            state = {
                k: params[v]
                for k, v in lamp["keys"].items()
                if isinstance(params.get(v), (bool, int, float))
            }
            if "power" in state:
                updates[lamp["uid"]] = state
        return updates

    async def send(self, lamp, state):
        async with self.lock:
            via_ble = False
            try:
                await self.link.send(lamp, state)
                via_ble = True
            except LinkError:
                pass
            route = "bluetooth"
            if not via_ble or self.policy == "mirror":
                can_write = (
                    self.policy != "local"
                    and not self.expired
                    and lamp.get("node")
                    and all(k in lamp["keys"] for k in state)
                )
                if not can_write and not via_ble:
                    raise HomeAssistantError(
                        "No Bluetooth route or matching Wi-Fi fallback for this light."
                    )
                if can_write:
                    payload = {lamp["keys"][k]: v for k, v in state.items()}
                    try:
                        await self.api.write(lamp["node"], lamp["device"], payload)
                        route = "bluetooth+rainmaker" if via_ble else "rainmaker"
                    except CloudError as error:
                        if isinstance(error, AuthError):
                            self.reauth()
                        if not via_ble:
                            raise HomeAssistantError(
                                "Bluetooth and RainMaker delivery failed."
                            ) from None
                        _LOGGER.warning(
                            "Bluetooth sent, but RainMaker mirroring failed"
                        )
            self.sent[lamp["uid"]] = time.monotonic()
            if lamp["address"]:
                self.data.pop(lamp["uid"], None)
            else:
                self.data[lamp["uid"]] = state
            return route


async def _updated(hass, entry):
    if entry.runtime_data.policy != entry.options.get("policy", "fallback"):
        await hass.config_entries.async_reload(entry.entry_id)


async def async_setup_entry(hass, entry):
    hub = entry.runtime_data = Hub(hass, entry)
    entry.async_on_unload(entry.add_update_listener(_updated))
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    if hub.policy != "local":
        entry.async_create_background_task(
            hass, hub.async_refresh(), "Oasis light status"
        )
    return True


async def async_unload_entry(hass, entry):
    if await hass.config_entries.async_unload_platforms(entry, PLATFORMS):
        await entry.runtime_data.link.close()
        return True
    return False
