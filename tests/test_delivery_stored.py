"""Showing a picture the frame already holds, over Bluetooth and without an upload."""

from __future__ import annotations

from dataclasses import replace
from datetime import timedelta
from typing import Any
from unittest.mock import AsyncMock, patch

from freezegun.api import FrozenDateTimeFactory
from homeassistant.exceptions import ServiceValidationError
import pytest

from custom_components.artframe_studio.api.app_frame import FrameStorage
from custom_components.artframe_studio.api.openapi import object_key
from custom_components.artframe_studio.const import PRIORITY_MANUAL
from custom_components.artframe_studio.delivery_late import TWICE_LASTS
from custom_components.artframe_studio.delivery_stored import NO_BLUETOOTH, NOT_ON_FRAME
from custom_components.artframe_studio.models import AlbumEntry, Delivery, DeliveryPhase

from .delivery_bluetooth_support import Link, bluetooth_no_waits, offline  # noqa: F401
from .delivery_support import Env, delivery_fast_sleep  # noqa: F401
from .eviction_support import eviction_env, send_one  # noqa: F401
from .test_delivery_bluetooth_full import full
from .test_delivery_bluetooth_lag import comes_back, names, restart, shown


async def two(make: Any) -> tuple[Env, Link, Delivery, str, str]:
    """Return a frame that got two pictures over Bluetooth, and the first of them."""
    env, link = await offline(make)
    await env.queue.resume_after_restart()
    first, first_key = await shown(env, link, 1)
    _second, second_key = await shown(env, link, 2)
    with patch("custom_components.artframe_studio.frame_sync._pause", AsyncMock()):
        await env.queue.sync.import_entries(env.coordinator.album or [], strict=False)
    return env, link, first, first_key, second_key


async def show(env: Env, image_id: str) -> Delivery:
    delivery = await env.queue.show_stored(image_id, priority=PRIORITY_MANUAL)
    await env.settle()
    return env.get(delivery)


async def test_a_stored_picture_is_shown_without_an_upload(make: Any) -> None:
    env, link, first, first_key, second_key = await two(make)
    uploads, album = len(env.frame.uploaded), len(env.frame.album)
    link.frame.commands.clear()
    done = await show(env, first.image_id)
    assert (done.phase, done.error) == (DeliveryPhase.SHOWN, None)
    entry = next(e for e in env.frame.album if e["key"] == first_key)
    assert link.frame.shown == entry["index"]
    assert (len(env.frame.uploaded), len(env.frame.album)) == (uploads, album)
    assert f"0f7a02{entry['index']:02x}" in link.frame.commands
    assert not any(c.startswith("0f7a01") for c in link.frame.commands)
    late = env.queue._last_shown()
    assert (late["bluetooth_key"], late["bluetooth_late"][-1]) == (first_key, first_key)
    assert second_key in late["bluetooth_late"]


async def test_the_picture_shown_before_is_late_afterwards(
    make: Any, freezer: FrozenDateTimeFactory
) -> None:
    """The cloud still names the first, and only then comes to the second: nobody chose that."""
    env, link, first, first_key, second_key = await two(make)
    await names(env, first_key)
    await show(env, first.image_id)
    await shown(env, link, 3, temporary_seconds=3600)
    await names(env, second_key)
    assert await comes_back(env, freezer) == first.image_id


@pytest.mark.parametrize("why", ["model", "no bluetooth", "reach", "not there"])
async def test_what_cannot_be_shown_is_refused_at_once(make: Any, why: str) -> None:
    env, link, first, *_ = await two(make)
    image_id = first.image_id
    if why == "model":
        env, link = await offline(make, 2)
    elif why == "no bluetooth":
        env.queue.bluetooth = None
    elif why == "reach":
        link.reachable = False
    else:
        image_id = (await env.image(9)).id
    with pytest.raises(ServiceValidationError) as err:
        await env.queue.show_stored(image_id, priority=PRIORITY_MANUAL)
    assert err.value.translation_key == {
        "reach": "stored_out_of_reach",
        "not there": "delete_not_found",
    }.get(why, "stored_needs_bluetooth")


async def test_a_picture_that_left_the_frame_meanwhile_ends_as_failed(make: Any) -> None:
    env, link, first, first_key, _ = await two(make)
    before = link.frame.shown
    env.frame.album[:] = [e for e in env.frame.album if e["key"] != first_key]
    done = await show(env, first.image_id)
    assert (done.phase, done.error, link.frame.shown) == (
        DeliveryPhase.FAILED,
        NOT_ON_FRAME,
        before,
    )


async def test_a_missed_frame_says_so_and_uploads_nothing(make: Any) -> None:
    env, link, first, *_ = await two(make)
    uploads = len(env.frame.uploaded)
    link.frame.present = False
    done = await show(env, first.image_id)
    assert (done.phase, done.error) == (DeliveryPhase.FAILED, NO_BLUETOOTH)
    assert len(env.frame.uploaded) == uploads


@pytest.mark.parametrize(("hours", "phase"), [(0, "shown"), (3, "expired")])
async def test_a_restart_on_the_way(
    make: Any, freezer: FrozenDateTimeFactory, hours: int, phase: str
) -> None:
    env, link, first, *_ = await two(make)
    await env.queue.sync.frame_lock.acquire()  # Home Assistant stops while this still waits
    delivery = await env.queue.show_stored(first.image_id, priority=PRIORITY_MANUAL)
    await env.wait_phase(delivery, DeliveryPhase.CONFIRMING)
    freezer.tick(timedelta(hours=hours))
    await restart(env, link)
    await env.settle()
    assert env.get(delivery).phase.value == phase


async def album_of(env: Env) -> list[AlbumEntry]:
    return list(await env.queue._app.list_album(env.info.device_id))


async def index_of(env: Env, key: str) -> int:
    return next(e["index"] for e in env.frame.album if e["key"] == key)


async def test_what_the_frame_says_it_shows_is_protected_until_the_cloud_names_it(
    make: Any,
) -> None:
    env, link, first, first_key, second_key = await two(make)
    await names(env, second_key)
    sync_map = env.queue.sync.map
    assert sync_map.told is None  # the cloud agrees
    await show(env, first.image_id)
    told = await index_of(env, first_key)
    assert sync_map.told == told
    await restart(env, link)
    await env.queue.sync.map.load()
    sync_map = env.queue.sync.map
    album = await album_of(env)
    cloud = FrameStorage(await index_of(env, second_key), frozenset(link.frame.listed))
    assert sync_map.on_display(cloud, album) == {told, cloud.selected}
    sync_map.storage = cloud
    showing = [
        e.image_index for e, m in zip(album, sync_map.marks(album), strict=True) if m["showing"]
    ]
    assert showing == [told]
    await names(env, first_key)
    assert sync_map.told is None


async def test_a_new_picture_sent_meanwhile_does_not_cost_the_one_on_display(make: Any) -> None:
    """The case before a second pull request: a full frame, and the cloud is still behind."""
    env, link, oldest = await full(make)
    with patch("custom_components.artframe_studio.frame_sync._pause", AsyncMock()):
        await env.queue.sync.import_entries(await album_of(env), strict=False)
    env.coordinator.set_album(await album_of(env))
    entry = min(await album_of(env), key=lambda e: e.album_id)
    assert entry.image_index == oldest
    image_id = env.queue.sync.map.entries[entry.album_id]["image_id"]
    assert (await show(env, image_id)).phase is DeliveryPhase.SHOWN
    assert link.frame.shown == oldest
    done = await send_one(env)
    assert (done.phase, done.error) == (DeliveryPhase.SHOWN, None)
    assert oldest in link.frame.listed
    assert entry.album_id in {e["id"] for e in env.frame.album}


async def test_a_picture_can_be_shown_then_another_then_it_again(
    make: Any, freezer: FrozenDateTimeFactory
) -> None:
    """The cloud then names A, B and A: only the last one is on display."""
    env, _link, first, a, b = await two(make)
    second = env.queue.sync.map.current.get(b) or next(
        r["image_id"] for r in env.queue.sync.map.entries.values() if r["object_key"] == b
    )
    await names(env, b)
    await show(env, first.image_id)
    await show(env, second)
    await show(env, first.image_id)
    late = env.queue._last_shown()["bluetooth_late"]
    assert late == [b, a, b, a]
    await names(env, a)
    # It can be the first A: B may still come, and it is old news then.
    assert env.queue._last_shown()["bluetooth_late"] == [a, b, a]
    await names(env, b)
    assert env.queue._is_late(b)
    await names(env, a)
    assert env.queue._last_shown()["bluetooth_late"] == [a]
    assert env.queue.sync.map.told is None
    # Chosen in the app now, B is news.
    await names(env, b)
    assert not env.queue._is_late(b)


async def test_a_cloud_that_skips_one_means_the_last_after_a_while(
    make: Any, freezer: FrozenDateTimeFactory
) -> None:
    env, _link, first, a, b = await two(make)
    second = next(
        r["image_id"] for r in env.queue.sync.map.entries.values() if r["object_key"] == b
    )
    await names(env, a)
    await show(env, second)
    await show(env, first.image_id)
    # However late the cloud hears of it, the time runs from when it names the picture.
    freezer.tick(TWICE_LASTS * 4)
    await names(env, a)
    assert env.queue._last_shown()["bluetooth_late"] == [a, b, a]
    freezer.tick(TWICE_LASTS + timedelta(minutes=1))
    await names(env, a)
    assert env.queue._last_shown()["bluetooth_late"] == [a]


async def test_a_new_picture_takes_over_from_a_stored_one_at_once(make: Any) -> None:
    env, link, first, first_key, second_key = await two(make)
    await names(env, second_key)
    await show(env, first.image_id)
    assert env.coordinator.display.cached_key == first_key

    async def report(_delivery: Delivery) -> None:
        env.frame.displayed = env.frame.album[0]["key"]  # this time the cloud hears of it at once
        await env.coordinator.async_refresh()

    with patch.object(env.queue, "_see_report", report):
        _third, third_key = await shown(env, link, 3)
    assert env.coordinator.display.cached_key == third_key


async def test_home_assistant_shows_what_is_on_display(make: Any) -> None:
    env, _link, first, first_key, second_key = await two(make)
    await names(env, second_key)
    assert env.coordinator.display is env.coordinator
    await show(env, first.image_id)
    assert env.coordinator.cached_key == second_key
    assert env.coordinator.display.cached_key == first_key
    await names(env, first_key)
    assert env.coordinator.display is env.coordinator


@pytest.mark.parametrize("why", ["twice", "unknown", "two holders", "turned", "waiting"])
async def test_only_what_surely_is_that_picture_can_be_shown(make: Any, why: str) -> None:
    env, link, first, first_key, _ = await two(make)
    sync_map, album = env.queue.sync.map, await album_of(env)
    [entry] = [e for e in album if object_key(e.main_url) == first_key]
    assert entry.album_id in env.queue.showable(album)
    record = sync_map.entries[entry.album_id]
    if why == "twice":
        sync_map.storage = FrameStorage(
            1, frozenset(link.frame.listed), frozenset({entry.image_index})
        )
    elif why == "unknown":
        sync_map.unknown = {entry.image_index}
    elif why == "two holders":
        sync_map.entries[999] = {**record}
    elif why == "turned":
        assert record["mounting"] == env.info.mounting
        record["mounting"] = 90
    else:
        env.queue._ctx[first.id].pop("bluetooth_key")
        record["on_frame"] = False
        album = [replace(e, on_frame=False) for e in album]
    assert entry.album_id not in env.queue.showable(album)


async def test_a_number_the_frame_does_not_hold_is_never_fetched(make: Any) -> None:
    env, link, first, first_key, _ = await two(make)
    link.frame.listed.remove(await index_of(env, first_key))
    link.frame.commands.clear()
    done = await show(env, first.image_id)
    assert (done.phase, done.error) == (DeliveryPhase.FAILED, NOT_ON_FRAME)
    assert not any(c.startswith("0f7a01") for c in link.frame.commands)


async def test_a_picture_that_comes_through_the_cloud_ends_what_the_frame_said(make: Any) -> None:
    env, link, first, first_key, second_key = await two(make)
    await names(env, second_key)
    await show(env, first.image_id)
    assert env.queue.sync.map.told == await index_of(env, first_key)
    env.queue.bluetooth = None
    env.frame.online = env.frame.display_on_upload = True
    delivery = await env.send(7)
    await env.settle()
    assert env.get(delivery).phase is DeliveryPhase.SHOWN
    await env.coordinator.async_refresh()
    await env.settle()
    assert env.queue.sync.map.told is None
    assert env.coordinator.display is env.coordinator
    assert link.frame.shown == await index_of(env, first_key)  # nobody asked it since


async def test_a_wish_to_keep_it_is_met_by_the_copy_on_the_frame(make: Any) -> None:
    """It can replace a send that was to be kept: no upload comes, so its place must not wait."""
    env, _link, first, first_key, _ = await two(make)
    sync_map = env.queue.sync.map
    await sync_map.want(first.image_id)
    await show(env, first.image_id)
    entry = next(e for e in await album_of(env) if object_key(e.main_url) == first_key)
    assert (sync_map.wanted, sync_map.kept) == ({}, {entry.album_id})
