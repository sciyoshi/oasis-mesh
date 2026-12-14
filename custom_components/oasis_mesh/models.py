"""Types shared by discovery, Home Assistant and the two command transports."""

from typing import Any, Literal, NotRequired, TypedDict

# External JSON and form data have variable schemas. Normalize them at import.
type RawRecord = dict[str, Any]
type Route = Literal["bluetooth", "rainmaker", "bluetooth+rainmaker"]


class LightState[Number: float = int](TypedDict):
    """Power with optional brightness in percent and temperature in kelvin."""

    power: bool
    brightness: NotRequired[Number]
    kelvin: NotRequired[Number]


# Cloud reports may include fractional levels. Mesh commands require integers.
type Report = LightState | LightState[float]


class CloudLight(TypedDict):
    node: str
    device: str
    keys: dict[str, str]
    model: str
    firmware: str | None
    serial: str | None
    mesh_name: str | None
    display: str


class Lamp(TypedDict):
    """Stored light. Only mapped lights have RainMaker parameters."""

    uid: str
    label: str
    room: str | None
    name: str | None
    address: int | None
    node: NotRequired[str]
    device: NotRequired[str]
    keys: NotRequired[dict[str, str]]
    model: NotRequired[str]
    firmware: NotRequired[str | None]


class Inventory(TypedDict):
    home: str
    net: str
    app: str
    reserved: list[list[int]]
    lights: list[Lamp]
