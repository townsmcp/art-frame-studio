"""The show_stored action: show a picture a first generation frame already holds."""

from __future__ import annotations

from typing import Any

from homeassistant.core import HomeAssistant, ServiceCall, SupportsResponse
import probatio

from .const import DOMAIN
from .service_schemas import TARGET
from .services_frames import each_frame, nobody_home_gate, priority
from .services_keep import Addressed

STORED_SCHEMA = probatio.Schema({**TARGET, probatio.Required("image_id"): str})


def async_setup_stored_service(hass: HomeAssistant, addressed: Addressed) -> None:
    """Register show_stored, open to every user like sending; ``addressed`` finds the frames."""

    async def show_stored(call: ServiceCall) -> dict[str, Any]:
        runtime, device_ids = await addressed(call)
        # Held back while nobody is home, but never kept for later: it may have left by then.
        sendable, held = await nobody_home_gate(call, runtime, device_ids)

        async def show(device_id: str) -> dict[str, Any]:
            delivery = await runtime.queues[device_id].show_stored(
                call.data["image_id"], priority=priority(call)
            )
            return {"id": delivery.id, "device_id": device_id, "phase": str(delivery.phase)}

        return {"deliveries": await each_frame(runtime, sendable, show), **held}

    hass.services.async_register(
        DOMAIN,
        "show_stored",
        show_stored,
        schema=STORED_SCHEMA,
        supports_response=SupportsResponse.OPTIONAL,
    )
