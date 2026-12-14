"""A separate light per vendor-model element or explicitly associated cloud light."""

from typing import override

from homeassistant.components.light import (
    ATTR_BRIGHTNESS,
    ATTR_COLOR_TEMP_KELVIN,
    ColorMode,
    LightEntity,
)
from homeassistant.const import STATE_OFF, STATE_ON
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity

from . import Hub, OasisEntry
from .const import DOMAIN
from .models import Lamp, LightState, Report

PARALLEL_UPDATES = 1


async def async_setup_entry(
    hass: HomeAssistant,
    entry: OasisEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    hub = entry.runtime_data
    async_add_entities([OasisLight(hub, lamp) for lamp in hub.inventory["lights"]])


class OasisLight(LightEntity, RestoreEntity):
    _attr_should_poll = False
    _attr_has_entity_name = True
    _attr_name = None
    _attr_is_on = None
    _attr_assumed_state = True
    _attr_min_color_temp_kelvin = 2000
    _attr_max_color_temp_kelvin = 4000

    def __init__(self, hub: Hub, lamp: Lamp) -> None:
        self.hub = hub
        self.lamp = lamp
        self._attr_unique_id = lamp["uid"]
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, lamp["uid"])},
            name=lamp["label"],
            manufacturer="Mixtiles",
            model=lamp.get("model", "Oasis"),
            sw_version=lamp.get("firmware"),
            suggested_area=lamp.get("room"),
        )
        keys = lamp.get("keys", {})
        self._attr_color_mode = (
            ColorMode.COLOR_TEMP
            if "kelvin" in keys and "brightness" in keys
            else ColorMode.BRIGHTNESS
            if "brightness" in keys
            else ColorMode.ONOFF
        )
        self._attr_supported_color_modes = {self._attr_color_mode}
        self._attr_extra_state_attributes = {
            "wifi_mapped": bool(lamp.get("node")),
            "mesh_mapped": bool(lamp["address"]),
        }

    @override
    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        last = await self.async_get_last_state()
        if last and last.state in (STATE_ON, STATE_OFF):
            self._attr_is_on = last.state == STATE_ON
            self._attr_brightness = last.attributes.get(ATTR_BRIGHTNESS)
            self._attr_color_temp_kelvin = last.attributes.get(ATTR_COLOR_TEMP_KELVIN)
        self.async_on_remove(self.hub.async_add_listener(self._update))
        self._sync_state()

    def _sync_state(self) -> None:
        state = self.hub.data.get(self.lamp["uid"])
        self._attr_available = bool(
            self.lamp["address"] or (self.hub.policy != "local" and state)
        )
        if state:
            self.apply(state, False)
        else:
            self._attr_assumed_state = True

    @callback
    def _update(self) -> None:
        self._sync_state()
        self.async_write_ha_state()

    def apply(self, state: Report, assumed: bool) -> None:
        self._attr_is_on = bool(state["power"])
        self._attr_assumed_state = assumed
        if "brightness" in state:
            self._attr_brightness = max(
                1, min(255, round(state["brightness"] * 255 / 100))
            )
        if "kelvin" in state and 2000 <= state["kelvin"] <= 4000:
            self._attr_color_temp_kelvin = int(state["kelvin"])

    async def _send(self, state: LightState) -> None:
        route = await self.hub.send(self.lamp, state)
        self._attr_extra_state_attributes = {
            **self._attr_extra_state_attributes,
            "last_transport": route,
        }
        self.apply(state, True)
        self.async_write_ha_state()

    @override
    async def async_turn_on(self, **kwargs: int) -> None:
        state: LightState = {"power": True}
        if ATTR_BRIGHTNESS in kwargs:
            if not kwargs[ATTR_BRIGHTNESS]:
                await self.async_turn_off()
                return
            state["brightness"] = max(
                1, min(100, round(kwargs[ATTR_BRIGHTNESS] * 100 / 255))
            )
        if ATTR_COLOR_TEMP_KELVIN in kwargs:
            state["kelvin"] = max(
                2000, min(4000, round(kwargs[ATTR_COLOR_TEMP_KELVIN]))
            )
        await self._send(state)

    @override
    async def async_turn_off(self, **kwargs: object) -> None:
        await self._send({"power": False})
