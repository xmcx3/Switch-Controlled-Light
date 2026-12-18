"""Helpers to hide controlled lights and attach virtual lights to devices.

The virtual light mirrors a controlled light. Showing both in the UI is
confusing, so the controlled light can be hidden. Hiding only affects the UI:
the controlled light keeps working and can still be called.
"""

from __future__ import annotations

import logging
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any

from homeassistant.components import timer as timer_domain
from homeassistant.config_entries import ConfigEntry, ConfigSubentry
from homeassistant.const import ATTR_ENTITY_ID, Platform
from homeassistant.core import Context, HomeAssistant, callback
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity_registry import RegistryEntryHider

from .const import CONF_CONTROL_LIGHTS, DOMAIN, SUBENTRY_TYPE_LIGHT

_LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class ControlledLight:
    """A light mirrored by a virtual light."""

    entity_id: str
    hide: bool = True
    main_entity: bool = True


def controlled_lights_of(
    source: ConfigEntry | ConfigSubentry | Mapping[str, Any],
) -> list[ControlledLight]:
    """Return the controlled lights stored on an entry, subentry or mapping.

    Version 3 stores a list of ``{"entity_id": ..., "hide": ...}`` dictionaries.
    The helper also understands the older shapes (a bare entity id or a list of
    entity ids) so migration code and not-yet-migrated data keep working.
    """
    if isinstance(source, ConfigEntry):
        raw = source.options.get(CONF_CONTROL_LIGHTS)
    elif isinstance(source, ConfigSubentry):
        raw = source.data.get(CONF_CONTROL_LIGHTS)
    else:
        raw = source.get(CONF_CONTROL_LIGHTS)

    return _parse_controlled_lights(raw)


def controlled_lights_to_options(lights: Iterable[ControlledLight]) -> list[dict[str, Any]]:
    """Serialize controlled lights for ``ConfigEntry.options``."""
    return [
        {
            "entity_id": light.entity_id,
            "hide": light.hide,
            "main_entity": light.main_entity,
        }
        for light in lights
    ]


def _parse_controlled_lights(raw: Any) -> list[ControlledLight]:
    """Parse every historical representation of the controlled light list."""
    if isinstance(raw, str):
        return [ControlledLight(raw)] if raw else []
    if not isinstance(raw, list):
        return []

    lights: list[ControlledLight] = []
    seen: set[str] = set()

    for item in raw:
        if isinstance(item, str):
            light = ControlledLight(item)
        elif isinstance(item, Mapping):
            entity_id = item.get("entity_id")
            if not isinstance(entity_id, str) or not entity_id:
                continue
            light = ControlledLight(
                entity_id,
                bool(item.get("hide", True)),
                bool(item.get("main_entity", True)),
            )
        else:
            continue

        if light.entity_id in seen:
            continue
        seen.add(light.entity_id)
        lights.append(light)

    return lights


async def async_restart_timer(
    hass: HomeAssistant,
    timer_entity_id: str | None,
    context: Context | None = None,
) -> None:
    """Restart the configured auto-close timer, if any."""
    if not timer_entity_id:
        return

    await hass.services.async_call(
        timer_domain.DOMAIN,
        timer_domain.SERVICE_CANCEL,
        {ATTR_ENTITY_ID: timer_entity_id},
        blocking=True,
        context=context,
    )
    await hass.services.async_call(
        timer_domain.DOMAIN,
        timer_domain.SERVICE_START,
        {ATTR_ENTITY_ID: timer_entity_id},
        blocking=True,
        context=context,
    )


@callback
def async_hide_control_lights(hass: HomeAssistant, entity_id: str) -> None:
    """Hide one controlled light in the UI.

    A light that is already hidden by another integration or the user is left
    alone: the hiding reason belongs to whoever set it first.
    """
    registry = er.async_get(hass)
    registry_entry = registry.async_get(entity_id)
    if registry_entry is None:
        return
    if registry_entry.hidden_by is not None:
        return
    registry.async_update_entity(
        entity_id,
        hidden_by=RegistryEntryHider.INTEGRATION,
    )


@callback
def async_unhide_control_lights(hass: HomeAssistant, entity_id: str) -> None:
    """Unhide one controlled light again.

    Only entities this integration hid are restored, so a light that was
    hidden by the user or another integration stays hidden.
    """
    registry = er.async_get(hass)
    registry_entry = registry.async_get(entity_id)
    if registry_entry is None:
        return
    if registry_entry.hidden_by is not RegistryEntryHider.INTEGRATION:
        return
    registry.async_update_entity(entity_id, hidden_by=None)


@callback
def async_sync_control_light_visibility(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Apply the configured visibility to every controlled light of an entry."""
    for light in controlled_lights_of(entry):
        if light.hide:
            async_hide_control_lights(hass, light.entity_id)
        else:
            async_unhide_control_lights(hass, light.entity_id)


@callback
def async_unhide_all_control_lights(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Unhide every controlled light of an entry.

    Used when the entry is removed or a light is no longer controlled, so the
    controlled light becomes visible again instead of staying hidden forever.
    """
    for light in controlled_lights_of(entry):
        async_unhide_control_lights(hass, light.entity_id)

    # Version 3 and older stored the lights in subentries instead of options.
    for subentry in entry.get_subentries_of_type(SUBENTRY_TYPE_LIGHT):
        for light in controlled_lights_of(subentry):
            async_unhide_control_lights(hass, light.entity_id)


@callback
def async_attach_to_controlled_devices(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Attach the virtual lights of an entry to their controlled light's device.

    Older versions created a device per light. The virtual lights now live on
    the device of the light they mirror, so the old devices become empty shells
    that are removed afterwards.
    """
    registry = er.async_get(hass)
    device_registry = dr.async_get(hass)

    # The entities are moved first and the old devices are removed afterwards.
    # Removing a device earlier could delete entities that still belong to it.
    old_device_ids: list[str] = []

    for light in controlled_lights_of(entry):
        controlled_entry = registry.async_get(light.entity_id)
        if controlled_entry is None or controlled_entry.device_id is None:
            continue

        target_device = device_registry.async_get(controlled_entry.device_id)
        if target_device is None:
            continue

        unique_id = f"{entry.entry_id}_{light.entity_id}"
        entity_id = registry.async_get_entity_id(Platform.LIGHT, DOMAIN, unique_id)
        if entity_id is None:
            continue

        registry_entry = registry.async_get(entity_id)
        if registry_entry is None or registry_entry.device_id == target_device.id:
            continue

        registry.async_update_entity(entity_id, device_id=target_device.id)

        if registry_entry.device_id and registry_entry.device_id not in old_device_ids:
            old_device_ids.append(registry_entry.device_id)

    for device_id in old_device_ids:
        _async_remove_device_if_empty(device_registry, registry, device_id)

    # Devices the integration created in an earlier version can also be left
    # behind empty: the virtual light may have been registered on the controlled
    # light's device right away, so it was never moved off the old one. Such a
    # device holds no entity and is removed here.
    for device in list(dr.async_entries_for_config_entry(device_registry, entry.entry_id)):
        _async_remove_device_if_empty(device_registry, registry, device.id)


@callback
def async_remove_virtual_entities(
    hass: HomeAssistant,
    entry: ConfigEntry,
    control_lights: Iterable[str | ControlledLight],
) -> None:
    """Delete the virtual entities of the given controlled lights.

    The entity registry entry is removed; the entity itself disappears on the
    next reload, which the options flow triggers by updating the entry.
    """
    registry = er.async_get(hass)
    for light in control_lights:
        entity_id = light.entity_id if isinstance(light, ControlledLight) else light
        unique_id = f"{entry.entry_id}_{entity_id}"
        virtual_entity_id = registry.async_get_entity_id(Platform.LIGHT, DOMAIN, unique_id)
        if virtual_entity_id is not None:
            registry.async_remove(virtual_entity_id)


@callback
def _async_remove_device_if_empty(
    device_registry: dr.DeviceRegistry,
    registry: er.EntityRegistry,
    device_id: str | None,
) -> None:
    """Remove a device of this integration once it holds no entity."""
    if not device_id:
        return

    device = device_registry.async_get(device_id)
    if device is None:
        return

    # Only devices this integration created may be removed. A device of another
    # integration (the controlled light's own device) is never touched, not
    # even when it carries one of our identifiers.
    if not device.identifiers or not all(domain == DOMAIN for domain, _ in device.identifiers):
        return

    if er.async_entries_for_device(registry, device.id, include_disabled_entities=True):
        return

    try:
        device_registry.async_remove_device(device.id)
    except KeyError:
        _LOGGER.warning("Could not remove device %s: device disappeared", device.id)
    else:
        _LOGGER.debug("Removed device %s after moving its entities", device.id)
