"""The Switch Controlled Light integration."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from types import MappingProxyType
from typing import Any

from homeassistant.components import switch as switch_domain
from homeassistant.config_entries import ConfigEntry, ConfigSubentry, UnknownSubEntry
from homeassistant.const import (
    ATTR_ENTITY_ID,
    CONF_NAME,
    STATE_OFF,
    STATE_ON,
    Platform,
)
from homeassistant.core import (
    Event,
    EventStateChangedData,
    HomeAssistant,
    callback,
)
from homeassistant.data_entry_flow import AbortFlow
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry
from homeassistant.helpers.event import async_track_state_change_event
from homeassistant.helpers.typing import ConfigType

from .const import (
    CONF_CLOSE_TIMER,
    CONF_CONTROL_LIGHTS,
    CONF_HIDE_CONTROL_LIGHT,
    CONF_NAME_SUFFIX,
    CONF_POWER_TIMEOUT,
    CONF_PRE_POWER_SENSOR,
    CONF_SWITCHES,
    CONF_WAIT_FOR_POWER,
    CONFIG_ENTRY_MINOR_VERSION,
    CONFIG_ENTRY_VERSION,
    DEFAULT_NAME_SUFFIX,
    DEFAULT_POWER_TIMEOUT,
    DOMAIN,
    EVENT_TIMER_FINISHED,
    PLATFORMS,
    SUBENTRY_TYPE_LIGHT,
)
from .helper import (
    ControlledLight,
    async_attach_to_controlled_devices,
    async_restart_timer,
    async_sync_control_light_visibility,
    async_unhide_all_control_lights,
    controlled_lights_of,
    controlled_lights_to_options,
)

_LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True, kw_only=True)
class SharedConfig:
    """Configuration shared by every light of a config entry."""

    name: str
    switch_entity_ids: list[str]
    timer_entity_id: str | None
    name_suffix: str
    control_lights: list[ControlledLight]
    wait_for_power: bool = False
    power_timeout: int = DEFAULT_POWER_TIMEOUT
    pre_power_sensor: str | None = None


type SwitchControlledLightConfigEntry = ConfigEntry[SharedConfig]

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Set up the Switch Controlled Light integration."""
    return True


def _name_suffix_of(entry: ConfigEntry) -> str:
    """Return the configured name suffix, falling back to the default."""
    suffix = entry.options.get(CONF_NAME_SUFFIX)
    if isinstance(suffix, str) and suffix.strip():
        return suffix
    return DEFAULT_NAME_SUFFIX


def _wait_for_power_of(entry: ConfigEntry) -> bool:
    """Return whether the virtual light waits for the switches to report "on"."""
    return bool(entry.options.get(CONF_WAIT_FOR_POWER, False))


def _power_timeout_of(entry: ConfigEntry) -> int:
    """Return the configured power timeout in seconds, falling back to the default."""
    timeout = entry.options.get(CONF_POWER_TIMEOUT)
    if isinstance(timeout, (int, float)) and not isinstance(timeout, bool) and timeout > 0:
        return int(timeout)
    return DEFAULT_POWER_TIMEOUT


def _pre_power_sensor_of(entry: ConfigEntry) -> str | None:
    """Return the configured pre-power trigger binary_sensor, if any."""
    sensor = entry.options.get(CONF_PRE_POWER_SENSOR)
    return sensor if isinstance(sensor, str) and sensor else None


async def async_migrate_entry(hass: HomeAssistant, entry: SwitchControlledLightConfigEntry) -> bool:
    """Migrate old config entries to the current layout.

    Version 1 kept ``control_lights`` in ``entry.options``. Version 2 keeps the
    shared configuration (name, switches and timer) in ``entry.options`` and
    moves the controlled light into one ``light`` subentry. Version 3 stores the
    controlled lights directly in ``entry.options`` and attaches the virtual
    lights to the device of the light they mirror.

    Entries describing the same switch group (same set of switches and the same
    timer) are merged into one entry. The entry with the smallest ``entry_id``
    is kept as primary; its switches/timer/name win. The other entries' lights
    become lights of the primary and the duplicate entries are removed
    asynchronously (never while this migration is holding the entry setup lock).
    """
    if entry.version > CONFIG_ENTRY_VERSION:
        _LOGGER.error(
            "Config entry %s has version %s which is newer than the supported version %s",
            entry.entry_id,
            entry.version,
            CONFIG_ENTRY_VERSION,
        )
        return False

    if entry.version == CONFIG_ENTRY_VERSION:
        # Already migrated; never touch a current version entry.
        return True

    if entry.version == 1 and not await _async_migrate_v1_to_v2(hass, entry):
        return False

    # Version 2 keeps the controlled lights in subentries; version 3 keeps them
    # in the entry options. The virtual lights also move to the device of the
    # light they mirror, which happens when the entry is set up.
    _async_migrate_v2_to_v3(hass, entry)

    hass.config_entries.async_update_entry(
        entry,
        version=CONFIG_ENTRY_VERSION,
        minor_version=CONFIG_ENTRY_MINOR_VERSION,
    )

    _LOGGER.debug("Migrated config entry %s to version %s", entry.entry_id, CONFIG_ENTRY_VERSION)
    return True


async def _async_migrate_v1_to_v2(
    hass: HomeAssistant, entry: SwitchControlledLightConfigEntry
) -> bool:
    """Move the controlled light of a version 1 entry into a subentry."""
    options = dict(entry.options)
    control_light = options.pop(CONF_CONTROL_LIGHTS, None)

    duplicates = _async_duplicate_entries(hass, entry)
    if duplicates:
        primary = min([entry, *duplicates], key=lambda candidate: candidate.entry_id)
        if primary is not entry:
            # Another entry is the primary. Move this entry's light over and ask
            # for this entry to be removed in the background. The migration must
            # not await another entry's setup lock, see _schedule_entry_removal.
            if _async_merge_lights(hass, entry, primary):
                _LOGGER.info(
                    "Merging config entry %s into %s (same switches and timer)",
                    entry.entry_id,
                    primary.entry_id,
                )
                _schedule_entry_removal(hass, entry.entry_id)
                return True
            _LOGGER.warning(
                "Could not merge config entry %s into %s; migrating it separately",
                entry.entry_id,
                primary.entry_id,
            )
            duplicates = []

    subentry: ConfigSubentry | None = None

    if isinstance(control_light, str) and control_light:
        # Another duplicate's migration may already have added a subentry with
        # this light to us (the non-primary path adds its light before the
        # primary migrates), so look it up by unique id instead of assuming
        # this entry has no subentries yet.
        subentry = next(
            (
                existing
                for existing in entry.get_subentries_of_type(SUBENTRY_TYPE_LIGHT)
                if existing.unique_id == control_light
            ),
            None,
        )
        if subentry is None:
            subentry = ConfigSubentry(
                data=MappingProxyType({CONF_CONTROL_LIGHTS: control_light}),
                subentry_type=SUBENTRY_TYPE_LIGHT,
                title=str(options.get(CONF_NAME) or entry.title),
                unique_id=control_light,
            )
            hass.config_entries.async_add_subentry(entry, subentry)

    if subentry is not None:
        _async_migrate_entity_registry(hass, entry, control_light, subentry)

    merged_duplicates: list[ConfigEntry] = []
    for duplicate in duplicates:
        if _async_merge_lights(hass, duplicate, entry):
            merged_duplicates.append(duplicate)
        else:
            _LOGGER.warning(
                "Could not merge all lights of config entry %s; keeping that entry",
                duplicate.entry_id,
            )

    hass.config_entries.async_update_entry(entry, options=options)

    for duplicate in merged_duplicates:
        _schedule_entry_removal(hass, duplicate.entry_id)

    _LOGGER.debug("Migrated config entry %s to version 2", entry.entry_id)
    return True


def _async_migrate_v2_to_v3(hass: HomeAssistant, entry: SwitchControlledLightConfigEntry) -> None:
    """Move the controlled lights of the light subentries into entry options.

    Version 2 kept the controlled lights in subentries, version 3 keeps them in
    the entry options. The virtual entities are re-keyed and detached from their
    subentry *before* the subentries are removed. ``async_remove_subentry``
    clears the entities that still carry the subentry id, so removing the
    subentries first would delete the virtual lights.
    """
    registry = entity_registry.async_get(hass)
    merged: list[ControlledLight] = []
    seen: set[str] = set()
    subentries_to_remove = list(entry.subentries.values())

    for subentry in entry.get_subentries_of_type(SUBENTRY_TYPE_LIGHT):
        hide = bool(subentry.data.get(CONF_HIDE_CONTROL_LIGHT, True))
        for light in controlled_lights_of(subentry):
            control_light = light.entity_id
            _async_rekey_virtual_light(
                registry,
                entry,
                subentry.subentry_id,
                control_light,
            )
            if control_light in seen:
                # Several subentries could hold the same light. Keep the first
                # occurrence; the duplicate virtual entity was removed while
                # re-keying it.
                continue
            seen.add(control_light)
            merged.append(ControlledLight(control_light, hide))

    options = dict(entry.options)
    options[CONF_CONTROL_LIGHTS] = controlled_lights_to_options(merged)
    hass.config_entries.async_update_entry(entry, options=options)

    # Critical ordering: every entity was re-keyed with config_subentry_id set
    # to None above, so removing the subentries can no longer delete them.
    for subentry in subentries_to_remove:
        try:
            hass.config_entries.async_remove_subentry(entry, subentry.subentry_id)
        except UnknownSubEntry:
            _LOGGER.debug(
                "Subentry %s of config entry %s was already removed",
                subentry.subentry_id,
                entry.entry_id,
            )


def _async_rekey_virtual_light(
    registry: entity_registry.EntityRegistry,
    entry: ConfigEntry,
    subentry_id: str,
    control_light: str,
) -> None:
    """Point a virtual light at the entry-level unique id, keeping its entity id."""
    old_unique_ids = (
        # Version 2 used the subentry id alone.
        f"{entry.entry_id}_{subentry_id}",
        # A subentry could hold a list of controlled lights; the unique id
        # then contained the controlled light as well.
        f"{entry.entry_id}_{subentry_id}_{control_light}",
    )
    entity_id = next(
        (
            found
            for old_unique_id in old_unique_ids
            if (found := registry.async_get_entity_id(Platform.LIGHT, DOMAIN, old_unique_id))
            is not None
        ),
        None,
    )
    if entity_id is None:
        return

    new_unique_id = f"{entry.entry_id}_{control_light}"
    existing_entity_id = registry.async_get_entity_id(Platform.LIGHT, DOMAIN, new_unique_id)
    if existing_entity_id == entity_id:
        # Already migrated; only detach it from the subentry.
        registry.async_update_entity(entity_id, config_subentry_id=None)
        return
    if existing_entity_id is not None:
        # Duplicate controlled light across subentries: the first one is kept.
        registry.async_remove(entity_id)
        return

    registry.async_update_entity(
        entity_id,
        new_unique_id=new_unique_id,
        config_subentry_id=None,
    )


def _shared_config_key(entry: ConfigEntry) -> tuple[frozenset[str], str | None]:
    """Return the identity used to decide whether entries describe one group.

    Switch order does not matter: the same set of switches is the same switch
    group. The timer has to match exactly (``None`` when not configured).
    """
    switches = entry.options.get(CONF_SWITCHES, [])
    timer = entry.options.get(CONF_CLOSE_TIMER)
    return (
        frozenset(str(switch) for switch in switches),
        timer if isinstance(timer, str) else None,
    )


def _async_duplicate_entries(hass: HomeAssistant, entry: ConfigEntry) -> list[ConfigEntry]:
    """Return other enabled entries describing the same switch group."""
    key = _shared_config_key(entry)
    return [
        other
        for other in hass.config_entries.async_entries(
            DOMAIN, include_ignore=False, include_disabled=False
        )
        if other.entry_id != entry.entry_id
        and other.version <= CONFIG_ENTRY_VERSION
        and _shared_config_key(other) == key
    ]


def _light_configs(entry: ConfigEntry) -> list[tuple[dict[str, Any], str, str | None]]:
    """Return the controlled lights of an entry, before or after migration."""
    if entry.version >= 2:
        return [
            (dict(subentry.data), subentry.title, subentry.unique_id)
            for subentry in entry.get_subentries_of_type(SUBENTRY_TYPE_LIGHT)
        ]

    control_light = entry.options.get(CONF_CONTROL_LIGHTS)
    if not isinstance(control_light, str) or not control_light:
        return []
    return [
        (
            {CONF_CONTROL_LIGHTS: control_light},
            str(entry.options.get(CONF_NAME) or entry.title),
            control_light,
        )
    ]


def _async_merge_lights(hass: HomeAssistant, source: ConfigEntry, target: ConfigEntry) -> bool:
    """Copy the controlled lights of ``source`` to ``target``.

    Returns True when every light is present on ``target`` (either added now or
    already present). A light already present is skipped, which keeps merging
    idempotent and handles two entries controlling the same light without a
    duplicate.
    """
    merged = True
    for data, title, unique_id in _light_configs(source):
        merged = _async_add_merged_light(hass, target, data, title, unique_id) and merged
    return merged


def _async_add_merged_light(
    hass: HomeAssistant,
    target: ConfigEntry,
    data: dict[str, Any],
    title: str,
    unique_id: str | None,
) -> bool:
    """Add a controlled light to ``target`` unless it is already there."""
    lights = controlled_lights_of(data)

    if target.version >= CONFIG_ENTRY_VERSION:
        return _async_merge_lights_into_options(hass, target, lights)

    if unique_id is not None and any(
        subentry.unique_id == unique_id for subentry in target.subentries.values()
    ):
        _LOGGER.warning(
            "Skipping duplicate controlled light %s while merging into config entry %s",
            unique_id,
            target.entry_id,
        )
        return True

    try:
        hass.config_entries.async_add_subentry(
            target,
            ConfigSubentry(
                data=MappingProxyType(dict(data)),
                subentry_type=SUBENTRY_TYPE_LIGHT,
                title=title,
                unique_id=unique_id,
            ),
        )
    except AbortFlow:
        # Another concurrent migration added the same unique id first.
        _LOGGER.warning(
            "Skipping already merged controlled light %s for config entry %s",
            unique_id,
            target.entry_id,
        )
        return True
    except Exception:
        _LOGGER.warning(
            "Could not merge controlled light %s into config entry %s",
            unique_id,
            target.entry_id,
            exc_info=True,
        )
        return False
    return True


def _async_merge_lights_into_options(
    hass: HomeAssistant,
    target: ConfigEntry,
    lights: list[ControlledLight],
) -> bool:
    """Append controlled lights to a version 3 entry's options."""
    current = controlled_lights_of(target)
    existing = {light.entity_id for light in current}
    added = False
    for light in lights:
        if light.entity_id in existing:
            _LOGGER.warning(
                "Skipping duplicate controlled light %s while merging into config entry %s",
                light.entity_id,
                target.entry_id,
            )
            continue
        existing.add(light.entity_id)
        current.append(light)
        added = True

    if added:
        options = dict(target.options)
        options[CONF_CONTROL_LIGHTS] = controlled_lights_to_options(current)
        hass.config_entries.async_update_entry(target, options=options)

    return True


def _schedule_entry_removal(hass: HomeAssistant, entry_id: str) -> None:
    """Remove a duplicate entry after the current setup finishes.

    ``ConfigEntries.async_remove`` takes the target entry's ``setup_lock``.
    Migrations run while holding their own entry's ``setup_lock`` and entries
    are set up concurrently, so awaiting the removal here could deadlock if two
    entries tried to remove each other. The removal therefore runs as a
    non-eager background task: the migration never waits for another entry's
    lock, and only the deterministic primary (or a non-primary removing itself)
    schedules removals.

    Removing an entry that is already gone (two migrations racing) is harmless.
    """

    async def _async_remove_entry() -> None:
        try:
            await hass.config_entries.async_remove(entry_id)
        except HomeAssistantError as err:
            _LOGGER.debug(
                "Config entry %s was already removed or could not be removed: %s",
                entry_id,
                err,
            )

    hass.async_create_task(
        _async_remove_entry(),
        f"{DOMAIN} merge removal {entry_id}",
        eager_start=False,
    )


def _async_migrate_entity_registry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    control_light: str,
    subentry: ConfigSubentry,
) -> None:
    """Re-key the old virtual light registry entry to the new unique id."""
    registry = entity_registry.async_get(hass)
    old_unique_id = f"{entry.entry_id}_{control_light}"
    entity_id = registry.async_get_entity_id(Platform.LIGHT, DOMAIN, old_unique_id)
    if entity_id is None:
        return
    registry.async_update_entity(
        entity_id,
        new_unique_id=f"{entry.entry_id}_{subentry.subentry_id}",
        config_subentry_id=subentry.subentry_id,
    )


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up Switch Controlled Light from a config entry."""
    options = entry.options
    name: str = str(options.get(CONF_NAME) or entry.title)
    timer_entity_id: str | None = options.get(CONF_CLOSE_TIMER)
    switch_entity_ids: list[str] = list(options.get(CONF_SWITCHES, []))
    control_lights = controlled_lights_of(entry)
    pre_power_sensor = _pre_power_sensor_of(entry)

    entry.runtime_data = SharedConfig(
        name=name,
        switch_entity_ids=switch_entity_ids,
        timer_entity_id=timer_entity_id,
        name_suffix=_name_suffix_of(entry),
        control_lights=control_lights,
        wait_for_power=_wait_for_power_of(entry),
        power_timeout=_power_timeout_of(entry),
        pre_power_sensor=pre_power_sensor,
    )

    if pre_power_sensor:
        await _async_setup_pre_power(
            hass, entry, pre_power_sensor, switch_entity_ids, timer_entity_id
        )

    async def auto_close_switch(event: Event) -> None:
        if event.data.get("entity_id") != timer_entity_id:
            return
        # Never cut power while a controlled light is still on. Turning the
        # switch off under a lit light would either turn it off or, when the
        # light restores its state after power returns, light it again later.
        if any(
            (state := hass.states.get(light.entity_id)) is not None and state.state == STATE_ON
            for light in control_lights
        ):
            _LOGGER.debug(
                "Timer %s finished while a controlled light of config entry %s is still on; "
                "keeping switches on",
                timer_entity_id,
                entry.entry_id,
            )
            return
        await hass.services.async_call(
            switch_domain.DOMAIN,
            switch_domain.SERVICE_TURN_OFF,
            {ATTR_ENTITY_ID: switch_entity_ids},
            blocking=False,
        )

    if timer_entity_id:
        entry.async_on_unload(hass.bus.async_listen(EVENT_TIMER_FINISHED, auto_close_switch))

    # Options are edited through the options flow, which updates the entry
    # directly, so reload on any entry update to (re)build entities.
    entry.async_on_unload(entry.add_update_listener(_async_update_listener))

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    _async_remove_legacy_shared_device(hass, entry)
    async_attach_to_controlled_devices(hass, entry)
    async_sync_control_light_visibility(hass, entry)
    return True


@callback
def _async_remove_legacy_shared_device(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Remove the empty shared device left behind by older versions.

    Older versions attached every light to one device identified by
    ``(DOMAIN, entry_id)``. The current model attaches the virtual light to the
    device of the controlled light, so the old device stays behind as an empty
    shell.

    The device is removed only if all of the following hold, so a device still
    in use can never be deleted:
    - its identifiers are exactly ``{(DOMAIN, entry_id)}`` (legacy format),
    - it is not attached to a config subentry,
    - no enabled or disabled entity is attached to it,
    - it has no child devices.
    """
    dev_reg = dr.async_get(hass)
    ent_reg = entity_registry.async_get(hass)
    legacy_identifiers = {(DOMAIN, entry.entry_id)}

    for device in dr.async_entries_for_config_entry(dev_reg, entry.entry_id):
        if device.identifiers != legacy_identifiers:
            continue
        if device.config_subentry_id is not None:
            continue
        if entity_registry.async_entries_for_device(
            ent_reg, device.id, include_disabled_entities=True
        ):
            continue
        if dr.async_entries_for_parent_device(dev_reg, device.id):
            continue
        try:
            dev_reg.async_remove_device(device.id)
        except KeyError:
            _LOGGER.warning(
                "Could not remove legacy device %s of config entry %s: device disappeared",
                device.id,
                entry.entry_id,
            )
        else:
            _LOGGER.debug(
                "Removed legacy shared device %s of config entry %s",
                device.id,
                entry.entry_id,
            )


async def _async_setup_pre_power(
    hass: HomeAssistant,
    entry: ConfigEntry,
    sensor_entity_id: str,
    switch_entity_ids: list[str],
    timer_entity_id: str | None,
) -> None:
    """Pre-energize the switches when the trigger sensor turns on.

    The sensor is a binary_sensor; only a real transition from ``off`` to
    ``on`` triggers. A restored state at startup, or a state coming from
    ``unavailable``/``unknown``, is ignored. When every switch already reports
    ``on`` there is nothing to do and the auto-close timer is left untouched.
    """

    async def _pre_power_sensor_changed(event: Event[EventStateChangedData]) -> None:
        old_state = event.data["old_state"]
        new_state = event.data["new_state"]
        if (
            old_state is None
            or old_state.state != STATE_OFF
            or new_state is None
            or new_state.state != STATE_ON
        ):
            return

        switch_states = {switch_id: hass.states.get(switch_id) for switch_id in switch_entity_ids}
        if all(state is not None and state.state == STATE_ON for state in switch_states.values()):
            return

        off_switches = [
            switch_id
            for switch_id, state in switch_states.items()
            if state is not None and state.state == STATE_OFF
        ]
        if not off_switches:
            _LOGGER.warning(
                "Pre-power trigger %s turned on, but no switch of %s can be turned on",
                sensor_entity_id,
                entry.entry_id,
            )
            return

        try:
            await hass.services.async_call(
                switch_domain.DOMAIN,
                switch_domain.SERVICE_TURN_ON,
                {ATTR_ENTITY_ID: off_switches},
                blocking=True,
            )
        except Exception:
            _LOGGER.warning(
                "Could not pre-energize switches %s for config entry %s",
                off_switches,
                entry.entry_id,
                exc_info=True,
            )
            return

        await async_restart_timer(hass, timer_entity_id)

    entry.async_on_unload(
        async_track_state_change_event(hass, sensor_entity_id, _pre_power_sensor_changed)
    )


async def _async_update_listener(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Reload the config entry after it was updated."""
    await hass.config_entries.async_reload(entry.entry_id)


async def async_remove_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Restore the controlled lights and clear stale subentries.

    ``ConfigEntries._async_remove`` deletes the entry from ``_entries`` before
    calling this hook, so ``async_remove_subentry`` cannot be used here: it
    goes through ``_async_update_entry``, which raises ``UnknownEntry`` once
    the entry is no longer registered. HA exposes no public API to reset the
    subentries of an already removed entry, so the detached in-memory mapping
    is cleared directly. Devices and entities are already cleaned up by
    ``ConfigEntries._async_clean_up`` (and the entry is no longer part of the
    store), so this only prevents a stale ``entry.subentries`` mapping from
    lingering in memory.

    This intentionally is not done in ``async_unload_entry``: unloading also
    happens on every reload (including our own options reloads), where clearing
    the subentries would destroy the integration's configuration.
    """
    # The controlled lights were hidden by this integration; they have to
    # become visible again now that the integration is gone.
    async_unhide_all_control_lights(hass, entry)

    if not entry.subentries:
        return
    try:
        entry.subentries = MappingProxyType({})
    except Exception:
        _LOGGER.warning(
            "Could not clear subentries of removed config entry %s",
            entry.entry_id,
            exc_info=True,
        )
    else:
        _LOGGER.debug("Cleared subentries of removed config entry %s", entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload a config entry."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
