"""Showing a picture the frame already holds, over the websocket."""

from __future__ import annotations

from typing import Any

from homeassistant.core import HomeAssistant
import pytest

from tests.album_app import AlbumApp, album_entry
from tests.panel_support import FakeRuntime, panel_rt, png

__all__ = ["panel_rt"]


async def call(client: Any, payload: dict[str, Any]) -> dict[str, Any]:
    """Send one command and return the reply."""
    await client.send_json_auto_id(payload)
    return await client.receive_json()  # type: ignore[no-any-return]


async def test_every_user_can_have_a_stored_picture_shown(
    hass: HomeAssistant, rt: FakeRuntime, hass_ws_client, hass_read_only_access_token
) -> None:
    client = await hass_ws_client(hass, hass_read_only_access_token)
    image = await rt.library.add(png(), title="a", source="test")
    show = {"type": "artframe_studio/frame/show", "device_id": "F1", "image_id": image.id}
    delivery = (await call(client, show))["result"]["delivery"]
    assert (delivery["image_id"], delivery["source"]) == (image.id, "stored")
    assert (await call(client, {**show, "device_id": "nope"}))["success"] is False


@pytest.mark.parametrize("shows", [set(), {2}])
async def test_the_album_says_what_can_be_shown(
    hass: HomeAssistant, rt: FakeRuntime, hass_ws_client, shows: set[int]
) -> None:
    rt.app = AlbumApp({"F1": [album_entry(n) for n in (3, 2, 1)]}, selected=43)
    rt.queues["F1"].shows = shows
    client = await hass_ws_client(hass)
    reply = await call(client, {"type": "artframe_studio/frame/album", "device_id": "F1"})
    assert {e["album_id"] for e in reply["result"]["entries"] if e["showable"]} == shows
