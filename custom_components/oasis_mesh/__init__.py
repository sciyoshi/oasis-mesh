"""Oasis. Load the cached home even when RainMaker is unavailable."""

import asyncio
import logging
import time
from datetime import timedelta
from typing import override

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator

from .api import Account, AuthError, CloudError
from .const import DOMAIN
from .inventory import node_id
from .models import Inventory, Lamp, LightState, Report, Route
from .transport import Link, LinkError

PLATFORMS = [Platform.LIGHT]
_LOGGER = logging.getLogger(__name__)


type OasisEntry = ConfigEntry[Hub]


class Hub(DataUpdateCoordinator[dict[str, Report]]):
    def __init__(self, hass: HomeAssistant, entry: OasisEntry) -> None:
        super().__init__(
            hass,
            _LOGGER,
            name=DOMAIN,
            config_entry=entry,
            update_interval=timedelta(seconds=45),
        )
        self.entry = entry
        self.inventory: Inventory = entry.data["inventory"]
        self.link = Link(hass, self.inventory)
        self.lock = asyncio.Lock()
        self.data = {}
        self.sent: dict[str, float] = {}
        self.policy = entry.options.get("policy", "fallback")
        self.expired = False

        def refresh(token: str) -> None:
            hass.config_entries.async_update_entry(
                entry, data={**entry.data, "refresh": token}
            )

        self.api = Account(
            async_get_clientsession(hass),
            entry.data["email"],
            entry.data["refresh"],
            refresh,
        )

    def reauth(self) -> None:
        if not self.expired:
            self.expired = True
            self.entry.async_start_reauth(self.hass)

    @override
    async def _async_update_data(self) -> dict[str, Report]:
        if self.policy == "local" or self.expired:
            return {}
        started = time.monotonic()
        try:
            nodes = {
                key: n
                for n in await self.api.nodes()
                if (key := node_id(n)) is not None
            }
        except AuthError:
            self.reauth()
            return {}
        except CloudError:
            return {}
        updates: dict[str, Report] = {}
        for lamp in self.inventory["lights"]:
            if "node" not in lamp or "keys" not in lamp or "device" not in lamp:
                continue
            node = nodes.get(lamp["node"])
            if node is None or started - self.sent.get(lamp["uid"], -100) < 20:
                continue
            connectivity = (node.get("status") or {}).get("connectivity") or {}
            if connectivity.get("connected") is False:
                continue
            params = (node.get("params") or {}).get(lamp["device"]) or {}
            keys = lamp["keys"]
            power = params.get(keys["power"])
            if not isinstance(power, (int, float)):
                continue
            state: LightState[float] = {"power": bool(power)}
            brightness = params.get(keys.get("brightness"))
            if isinstance(brightness, (int, float)):
                state["brightness"] = brightness
            kelvin = params.get(keys.get("kelvin"))
            if isinstance(kelvin, (int, float)):
                state["kelvin"] = kelvin
            updates[lamp["uid"]] = state
        return updates

    async def send(self, lamp: Lamp, state: LightState) -> Route:
        async with self.lock:
            via_ble = False
            try:
                await self.link.send(lamp, state)
                via_ble = True
            except LinkError:
                pass
            route: Route = "bluetooth"
            if not via_ble or self.policy == "mirror":
                if (
                    self.policy != "local"
                    and not self.expired
                    and "node" in lamp
                    and "device" in lamp
                    and "keys" in lamp
                    and state.keys() <= lamp["keys"].keys()
                ):
                    keys = lamp["keys"]
                    payload: dict[str, int | bool] = {keys["power"]: state["power"]}
                    if "brightness" in state:
                        payload[keys["brightness"]] = state["brightness"]
                    if "kelvin" in state:
                        payload[keys["kelvin"]] = state["kelvin"]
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
                elif not via_ble:
                    raise HomeAssistantError(
                        "No Bluetooth route or matching Wi-Fi fallback for this light."
                    )
            self.sent[lamp["uid"]] = time.monotonic()
            if lamp["address"] is not None:
                self.data.pop(lamp["uid"], None)
            else:
                self.data[lamp["uid"]] = state
            return route


async def _updated(hass: HomeAssistant, entry: OasisEntry) -> None:
    if entry.runtime_data.policy != entry.options.get("policy", "fallback"):
        await hass.config_entries.async_reload(entry.entry_id)


async def async_setup_entry(hass: HomeAssistant, entry: OasisEntry) -> bool:
    hub = entry.runtime_data = Hub(hass, entry)
    entry.async_on_unload(entry.add_update_listener(_updated))
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    if hub.policy != "local":
        entry.async_create_background_task(
            hass, hub.async_refresh(), "Oasis light status"
        )
    return True


async def async_unload_entry(hass: HomeAssistant, entry: OasisEntry) -> bool:
    if await hass.config_entries.async_unload_platforms(entry, PLATFORMS):
        await entry.runtime_data.link.close()
        return True
    return False
