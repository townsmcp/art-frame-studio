"""Showing a picture a first generation frame already holds, without uploading it again.

Goes through the queue like any other picture, so the history, a slideshow's pause and a temporary
show treat it as a person's choice. It has one way only: the cloud has no command for it.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any, Literal

from homeassistant.exceptions import ServiceValidationError
from homeassistant.util import dt as dt_util

from .api.bluetooth import Outcome
from .api.openapi import object_key
from .const import DOMAIN
from .delivery_bluetooth import BluetoothMixin
from .models import AlbumEntry, Delivery, DeliveryPhase, log_id

if TYPE_CHECKING:
    from .library import Library

_LOGGER = logging.getLogger(__name__)

SOURCE_STORED = "stored"

NOT_ON_FRAME = "not_on_frame"
NO_BLUETOOTH = "no_bluetooth"


def _refused(key: str, **placeholders: str) -> ServiceValidationError:
    return ServiceValidationError(
        translation_domain=DOMAIN,
        translation_key=key,
        translation_placeholders=placeholders or None,
    )


async def _nothing(_shown: int) -> None:
    """Nothing is requested, so there is nothing to note for a restart."""


class StoredMixin(BluetoothMixin):
    """Has a frame in Bluetooth reach show one of the pictures in its memory."""

    _library: Library

    if TYPE_CHECKING:

        async def submit(
            self,
            image_id: str,
            *,
            fit: Literal["cover", "contain"] = "cover",
            priority: int,
            source: str,
            temporary_seconds: int | None = None,
        ) -> Delivery:
            """Queue an image for this frame."""
            ...

        def _fit_of(self, image_id: str) -> Any: ...

        def _checkpoint(self, delivery: Delivery) -> None: ...

        async def _deliver(self, delivery: Delivery) -> None: ...

    @property
    def shows_stored(self) -> bool:
        """Return True when this frame can be told over Bluetooth to show what it holds."""
        return self.bluetooth is not None and self._app is not None and self.frame.fetches_on_wake

    async def show_stored(self, image_id: str, *, priority: int) -> Delivery:
        """Queue a picture the frame holds; refused at once when it can not be shown that way."""
        if not self.shows_stored:
            raise _refused("stored_needs_bluetooth", frame=self.frame.name)
        if self._stored_entry(self._coordinator.album or [], image_id) is None:
            raise _refused("delete_not_found")
        assert self.bluetooth is not None
        if not self.bluetooth.reachable:
            raise _refused("stored_out_of_reach", frame=self.frame.name)
        return await self.submit(
            image_id, fit=self._fit_of(image_id), priority=priority, source=SOURCE_STORED
        )

    def showable(self, album: list[AlbumEntry]) -> set[int]:
        """Return the album entries this frame can show at once, by their id."""
        if not self.shows_stored:
            return set()
        return {e.album_id for e in album if self._surely_held(e, album)}

    def _surely_held(self, entry: AlbumEntry, album: list[AlbumEntry]) -> bool:
        """Return True when the number belongs to this picture alone and it hangs upright.

        The cloud can learn late what the frame got over Bluetooth, so that counts as held too.
        """
        index, sync_map = entry.image_index, self.sync.map
        record = sync_map.entries.get(entry.album_id)
        if record is None or sync_map.holders(index) != [entry.album_id]:
            return False
        if index in sync_map.unknown or sum(e.image_index == index for e in album) != 1:
            return False
        if sync_map.storage is not None and index in sync_map.storage.twice:
            return False
        if record.get("mounting") not in (None, self.frame.mounting):
            return False  # it would hang on its side or upside down
        got = {c.get("bluetooth_key") for c in self._ctx.values()}
        held = entry.on_frame and sync_map.explained(index, album)
        return held or object_key(entry.main_url) in got

    def _stored_entry(self, album: list[AlbumEntry], image_id: str) -> AlbumEntry | None:
        """Return the newest picture on the frame whose library copy is this one."""
        ids = self.showable(album)
        entries = self.sync.map.entries
        held = [
            e for e in album if e.album_id in ids and entries[e.album_id]["image_id"] == image_id
        ]
        return max(held, key=lambda e: e.album_id, default=None)

    async def _deliver_any(self, delivery: Delivery) -> None:
        """Work on a delivery: one of a stored picture sends nothing."""
        if delivery.source == SOURCE_STORED:
            await self._deliver_stored(delivery)
        else:
            await self._deliver(delivery)

    async def _deliver_stored(self, delivery: Delivery) -> None:
        started = self._ctx[delivery.id].get("confirm_started")
        if started and not self._still_next(started):
            # Home Assistant was away for a while: the picture may not be wanted any more.
            await self._finish(delivery, DeliveryPhase.EXPIRED)
            return
        self._checkpoint(delivery)
        t0 = dt_util.utcnow()
        delivery = await self._set(
            delivery,
            phase=DeliveryPhase.CONFIRMING,
            work_started_at=delivery.work_started_at or t0,
            ctx={
                "confirm_started": started or t0.isoformat(),
                "baseline_key": self._reported_key(),
                "mounting": self.frame.mounting,
            },
        )
        async with self.sync.frame_lock:
            # Listed now: the picture may have left the frame since somebody asked for it.
            album = await self._list_album()
            self._coordinator.set_album(album)
            entry = self._stored_entry(album, delivery.image_id)
            if entry is None or self.bluetooth is None:
                await self._finish(delivery, DeliveryPhase.FAILED, NOT_ON_FRAME)
                return
            self._checkpoint(delivery)
            outcome = await self.bluetooth.fetch_and_show(
                entry.image_index, known=True, on_request=_nothing, only_show=True
            )
        delivery = self._deliveries[delivery.id]
        if outcome is not Outcome.SHOWN:
            _LOGGER.debug("%s did not show a stored picture", log_id(self.frame.device_id))
            why = NOT_ON_FRAME if outcome is Outcome.NOT_HELD else NO_BLUETOOTH
            await self._finish(delivery, DeliveryPhase.FAILED, why)
            return
        # It can take the place of a send that was to be kept, and no upload comes any more.
        await self.sync.map.already_there(delivery.image_id)
        await self._shown_now(delivery, entry, t0)
