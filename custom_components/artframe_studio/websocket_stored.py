"""Websocket command frame/show: show a picture the frame already holds."""

from __future__ import annotations

from typing import Any

from homeassistant.components import websocket_api
from homeassistant.core import HomeAssistant
import probatio

from . import wire
from .const import DOMAIN, PRIORITY_MANUAL
from .websocket_common import Connection, _require_frame, _rt, _sign


@websocket_api.websocket_command(
    {
        probatio.Required("type"): f"{DOMAIN}/frame/show",
        probatio.Required("device_id"): str,
        probatio.Required("image_id"): str,
    }
)
@websocket_api.async_response
async def ws_frame_show(hass: HomeAssistant, connection: Connection, msg: dict[str, Any]) -> None:
    """Queue a picture the frame holds, open to every user like sending; nothing is uploaded."""
    rt = _rt(hass)
    device_id = msg["device_id"]
    _require_frame(rt, device_id)
    delivery = await rt.queues[device_id].show_stored(msg["image_id"], priority=PRIORITY_MANUAL)
    connection.send_result(
        msg["id"], {"delivery": wire.delivery_entry(rt, delivery, _sign(hass, connection))}
    )
