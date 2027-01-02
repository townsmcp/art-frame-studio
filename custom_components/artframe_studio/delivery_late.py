"""What the frame last got over Bluetooth while the cloud still names an older picture.

The cloud learns what a first generation frame shows only later, sometimes one picture after the
other. Until then its report is old news: not somebody else's choice, and not what is on display.
Kept with the delivery that was shown, so it lasts over a restart. ``bluetooth_late`` there lists
what the cloud may still name, in the order the frame got it, the picture on display last.
"""

from __future__ import annotations

from datetime import datetime, timedelta
import logging
from typing import TYPE_CHECKING, Any

from homeassistant.util import dt as dt_util

from .api.errors import ApiUnavailableError
from .api.openapi import object_key
from .const import DOMAIN, FRAME_ALBUM_LIMIT, REPLACED_POLLS
from .coordinator import HeldPicture, fetch_bytes
from .models import AlbumEntry, Delivery, DeliveryPhase, FrameInfo, FrameStatus, log_id

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant

    from .coordinator import FrameCoordinator
    from .frame_sync import FrameSync

_LOGGER = logging.getLogger(__name__)

# A picture can be in the list twice (A, B, A). Once the cloud has named it this long, it means the
# last one. Counted from there: the cloud itself can take hours to hear of any of them.
TWICE_LASTS = timedelta(hours=2)


class LateReportMixin:
    """Tells a late report of the cloud from a new choice."""

    # The last report counted, and how many in a row named a picture that is not in the list.
    _counted: FrameStatus | None = None
    _unlisted: int = 0

    _hass: HomeAssistant
    _coordinator: FrameCoordinator
    _deliveries: dict[str, Delivery]
    _ctx: dict[str, dict[str, Any]]
    frame: FrameInfo
    sync: FrameSync

    if TYPE_CHECKING:

        async def _save(self) -> None: ...

    def _reported_key(self) -> str | None:
        """Return the picture the cloud names, None when it names none."""
        status = self._coordinator.data
        return status.reported.object_key if status and status.reported else None

    def _last_shown(self) -> dict[str, Any]:
        """Return the notes of the delivery the frame showed last."""
        shown = [d for d in self._deliveries.values() if d.phase is DeliveryPhase.SHOWN]
        last = max(shown, key=lambda d: d.updated_at, default=None)
        return self._ctx.get(last.id, {}) if last else {}

    def _known_key(self, key: str | None) -> bool:
        """Return True for a picture the cloud may still name without anybody having chosen it."""
        return key is not None and key in (self._last_shown().get("bluetooth_late") or ())

    def _is_late(self, key: str | None) -> bool:
        """Return True while the cloud names a picture from before the one on display."""
        return self._known_key(key) and key != self._last_shown().get("bluetooth_key")

    def _still_to_come(self) -> list[str]:
        """Return the list without the pictures the cloud has moved past."""
        listed: list[str] = self._last_shown().get("bluetooth_late") or []
        key = self._reported_key()
        if key not in listed:
            return listed
        since = self._last_shown().get("bluetooth_named")
        if since and dt_util.utcnow() - datetime.fromisoformat(since) > TWICE_LASTS:
            return listed[len(listed) - 1 - listed[::-1].index(key) :]
        return listed[listed.index(key) :]

    def _late_after(self, own: str) -> dict[str, Any]:
        """Return the notes for a picture ``own`` just seen on the frame over Bluetooth."""
        key, listed = self._reported_key(), self._still_to_come()
        if key == own:
            # A picture shown again can be the one the cloud still names, with others to come.
            listed = listed if key in listed and len(listed) > 1 else []
        elif key is not None and key not in listed:
            listed = [*listed, key]
        self._unlisted = 0
        listed = listed[:-1] if listed[-1:] == [own] else listed
        # Besides the one it names now, the cloud can only come to one that is still in the album.
        listed = [*listed[:1], *listed[1:][-FRAME_ALBUM_LIMIT:]]
        return {"bluetooth_key": own, "bluetooth_late": [*listed, own]}

    def _see_caught_up(self) -> None:
        """Forget what the cloud has moved past: from then on a report of it is news.

        A picture that is not in the list takes several reports in a row: a first generation frame
        can name another one of its album for a poll.
        """
        status = self._coordinator.data
        notes = self._last_shown()
        if status is self._counted:
            return
        if not (listed := notes.get("bluetooth_late")):
            # The last picture came the cloud's way: what the frame said before is over.
            self._told_over()
            return
        self._counted = status
        if (key := self._reported_key()) is None:
            return
        self._unlisted = 0 if key in listed else self._unlisted + 1
        left = [] if self._unlisted >= REPLACED_POLLS else self._still_to_come()
        if not left or left == [key]:
            # The cloud names what is on display again, or somebody chose another picture.
            self._told_over()
        named = notes.get("bluetooth_named")
        if key != notes.get("bluetooth_key"):
            notes.pop("bluetooth_named", None)
        elif named is None:
            notes["bluetooth_named"] = dt_util.utcnow().isoformat()
        if left != listed or named != notes.get("bluetooth_named"):
            notes["bluetooth_late"] = left
            # Home Assistant does not unload its entries when it stops, so this cannot wait.
            self._hass.async_create_task(
                self._save(), f"{DOMAIN} late report {self.frame.device_id}"
            )

    async def _show_told(self, entry: AlbumEntry) -> None:
        """Have Home Assistant show what is on display while the cloud still names another one."""
        key = object_key(entry.main_url)
        if not self._is_late(self._reported_key()):
            self._coordinator.show_told(None)
            return
        try:
            picture = await fetch_bytes(self._hass, entry.main_url)
        except ApiUnavailableError as err:
            _LOGGER.debug("No preview for %s: %s", log_id(self.frame.device_id), err)
            self._coordinator.show_told(None)
            return
        self._coordinator.show_told(HeldPicture(picture, key))

    def _told_over(self) -> None:
        self._coordinator.show_told(None)
        if self.sync.map.told is not None:
            self._hass.async_create_task(
                self.sync.map.note_told(None), f"{DOMAIN} display {self.frame.device_id}"
            )
