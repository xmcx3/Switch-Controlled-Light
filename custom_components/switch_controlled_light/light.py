"""Support for Switch Controlled Light."""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from homeassistant.components import light as light_domain
from homeassistant.components import switch as switch_domain
from homeassistant.components import timer as timer_domain
from homeassistant.components.light import (
    ATTR_BRIGHTNESS,
    ATTR_COLOR_MODE,
    ATTR_COLOR_TEMP_KELVIN,
    ATTR_EFFECT,
    ATTR_EFFECT_LIST,
    ATTR_FLASH,
    ATTR_HS_COLOR,
    ATTR_MAX_COLOR_TEMP_KELVIN,
    ATTR_MIN_COLOR_TEMP_KELVIN,
    ATTR_RGB_COLOR,
    ATTR_RGBW_COLOR,
    ATTR_RGBWW_COLOR,
    ATTR_SUPPORTED_COLOR_MODES,
    ATTR_TRANSITION,
    ATTR_WHITE,
    ATTR_XY_COLOR,
    ColorMode,
    LightEntity,
    LightEntityFeature,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import (
    ATTR_ENTITY_ID,
    ATTR_FRIENDLY_NAME,
    STATE_OFF,
    STATE_ON,
    STATE_UNAVAILABLE,
)
from homeassistant.core import (
    Event,
    EventStateChangedData,
    HomeAssistant,
    callback,
)
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.event import async_track_state_change_event

from . import SharedConfig
from .const import DOMAIN, OPTION_WRITTEN_NAME, RETRY_DELAY

_LOGGER = logging.getLogger(__name__)

# Attributes forwarded to the controlled light's turn_on service.
FORWARDED_ATTRIBUTES: frozenset[str] = frozenset(
    {
        ATTR_BRIGHTNESS,
        ATTR_COLOR_TEMP_KELVIN,
        ATTR_EFFECT,
        ATTR_FLASH,
        ATTR_HS_COLOR,
        ATTR_RGB_COLOR,
        ATTR_RGBW_COLOR,
        ATTR_RGBWW_COLOR,
        ATTR_TRANSITION,
        ATTR_WHITE,
        ATTR_XY_COLOR,
    }
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up Switch Controlled Light from a config entry.

    One virtual light entity is created per controlled light, all of them
    sharing the entry's switches and optional timer.
    """
    shared: SharedConfig = entry.runtime_data

    if not shared.control_lights:
        _LOGGER.warning(
            "Config entry %s has no controlled light configured; no virtual light is created",
            entry.entry_id,
        )
        return

    async_add_entities(
        [
            SwitchControlledLight(
                hass,
                shared,
                light.entity_id,
                entry.entry_id,
                light.main_entity,
            )
            for light in shared.control_lights
        ],
        config_subentry_id=None,
    )


class SwitchControlledLight(LightEntity):
    """Representation of a Switch Controlled Light."""

    _attr_should_poll = False

    # The entity is attached to the controlled light's own device, so the
    # device name must not be prefixed to the entity name. The name is built
    # from the controlled light's friendly name instead.
    _attr_has_entity_name = False

    def __init__(
        self,
        hass: HomeAssistant,
        shared: SharedConfig,
        control_light_entity_id: str,
        entry_id: str,
        main_entity: bool = True,
    ) -> None:
        """Initialize the Switch Controlled Light."""
        self._hass = hass
        self._switch_entity_ids = shared.switch_entity_ids
        self._control_light_entity_id = control_light_entity_id
        self._timer_id = shared.timer_entity_id
        self._name_suffix = shared.name_suffix
        self._main_entity = main_entity
        self._wait_for_power = shared.wait_for_power
        self._power_timeout = shared.power_timeout

        # Until the controlled light has reported state we cannot derive
        # accurate capabilities; fall back to on/off as the safe default.
        self._attr_color_mode: ColorMode | str | None = ColorMode.UNKNOWN
        self._attr_supported_color_modes: set[ColorMode | str] | None = {ColorMode.ONOFF}

        # The entity attaches to the device of the controlled light instead of
        # creating a device of its own, so it shows up next to the light it
        # mirrors. The device is resolved right away because the entity
        # platform reads ``device_entry`` before the entity is added.
        self._attach_to_controlled_device()

        # The name is derived from the controlled light's friendly name. It has
        # to be known before the entity is registered, because the registry
        # stores it as the original name and prefixes the device name to it.
        # When the controlled light has no friendly name yet, the entity id is
        # used and the name is derived later on.
        #
        # A virtual light that is the main entity of its device has no name of
        # its own: Home Assistant shows it with the name of the device. The
        # name is only written to the registry, the entity itself keeps it so
        # it can fall back to it when the flag is turned off later.
        name = self._build_name()
        self._attr_name = name if name is not None else control_light_entity_id
        self._name_from_controlled_light = name is not None

        # The unique id stays stable across the migration to version 3 so
        # existing registry entries (and the entity ids users reference in
        # their automations) are reused.
        self._attr_unique_id = f"{entry_id}_{control_light_entity_id}"
        # The entity id follows the controlled light so the virtual light is
        # easy to correlate with the light it mirrors. A valid entity id with
        # this platform's domain is a suggestion, not a hard assignment: HA
        # derives ``internal_integration_suggested_object_id`` from it, so it
        # is never device-name prefixed and never hits the invalid-id (2027.2)
        # or wrong-domain (2027.5) deprecations. Registry appends a numeric
        # suffix when the controlled light itself owns that entity id.
        # Existing entries keep their entity id: the unique id is unchanged,
        # so the registry entry is reused and its entity id is not regenerated.
        self.entity_id = control_light_entity_id

    async def async_added_to_hass(self) -> None:
        """Register state change listeners when the entity is added."""
        await super().async_added_to_hass()

        for switch_entity_id in self._switch_entity_ids:
            self.async_on_remove(
                async_track_state_change_event(
                    self._hass, switch_entity_id, self._switch_state_changed
                )
            )

        self.async_on_remove(
            async_track_state_change_event(
                self._hass,
                self._control_light_entity_id,
                self._control_light_state_changed,
            )
        )

        self._update_state()
        self._apply_registry_name()

    def _apply_registry_name(self) -> None:
        """Set the registry name of the virtual light.

        The entity shares the device of the controlled light. Without an own
        registry name, Home Assistant composes the display name from the device
        name and the entity name. The registry name replaces that composition,
        so the virtual light is shown with its own name only.

        A virtual light that is the main entity of the device has no name of
        its own, so its registry name is empty and Home Assistant shows the
        device name instead.

        A name the user set in the registry is kept. The name this integration
        wrote is remembered in the entity options, so a registry name that
        differs from it was set by the user. A registry name that equals the
        name this integration derives is treated as its own as well: that is
        the name it wrote before the option was introduced.
        """
        if self.registry_entry is None:
            return

        current_name = self.registry_entry.name
        if current_name is not None and not self._is_own_name(current_name):
            # The user renamed the entity; keep their choice.
            return

        if self._main_entity and self.registry_entry.device_id is not None:
            self._write_registry_name("")
            return

        if not self._name_from_controlled_light:
            return

        self._write_registry_name(self._attr_name)

    def _is_own_name(self, name: str) -> bool:
        """Return whether the registry name was written by this integration."""
        written_name = self.registry_entry.options.get(DOMAIN, {}).get(OPTION_WRITTEN_NAME)
        if written_name is not None:
            return name == written_name
        # The option was introduced later, so an entity created before it has
        # no remembered name. The derived name is the one the integration wrote
        # back then, so it is taken as its own.
        return self._name_from_controlled_light and name == self._attr_name

    def _write_registry_name(self, name: str) -> None:
        """Write a name to the registry and remember it as ours.

        The name is stored in the entity options, so it can be told apart from
        a name the user set in the registry.
        """
        registry = er.async_get(self._hass)
        options = dict(self.registry_entry.options.get(DOMAIN, {}))
        options[OPTION_WRITTEN_NAME] = name
        registry.async_update_entity_options(self.entity_id, DOMAIN, options)
        registry.async_update_entity(self.entity_id, name=name)

    def _attach_to_controlled_device(self) -> None:
        """Attach the entity to the device of the controlled light.

        The virtual light lives on the same device as the light it mirrors, so
        both show up together in the device page. When the controlled light has
        no device (a YAML or template light, or one that is not loaded yet),
        the entity stays without a device.
        """
        registry = er.async_get(self._hass)
        controlled_entry = registry.async_get(self._control_light_entity_id)
        if controlled_entry is None or controlled_entry.device_id is None:
            return

        device = dr.async_get(self._hass).async_get(controlled_entry.device_id)
        if device is None:
            return

        self.device_entry = device

    @callback
    def _switch_state_changed(self, event: Event[EventStateChangedData]) -> None:
        """Handle switch state changes."""
        self._update_state()
        self.async_write_ha_state()

    @callback
    def _control_light_state_changed(self, event: Event[EventStateChangedData]) -> None:
        """Handle controlled light state changes."""
        self._update_state()
        self.async_write_ha_state()

    @callback
    def _update_state(self) -> None:
        """Update the entity state from switches and the controlled light."""
        light_state = self._hass.states.get(self._control_light_entity_id)
        if light_state is None:
            return

        switch_states = [
            state
            for switch_id in self._switch_entity_ids
            if (state := self._hass.states.get(switch_id)) is not None
        ]
        all_states = [light_state, *switch_states]

        self._attr_available = all(state.state != STATE_UNAVAILABLE for state in switch_states)
        self._attr_is_on = all(state.state == STATE_ON for state in all_states)

        self._update_name()

        attrs = light_state.attributes
        self._attr_brightness = attrs.get(ATTR_BRIGHTNESS)
        self._attr_hs_color = attrs.get(ATTR_HS_COLOR)
        self._attr_rgb_color = attrs.get(ATTR_RGB_COLOR)
        self._attr_rgbw_color = attrs.get(ATTR_RGBW_COLOR)
        self._attr_rgbww_color = attrs.get(ATTR_RGBWW_COLOR)
        self._attr_xy_color = attrs.get(ATTR_XY_COLOR)
        self._attr_color_temp_kelvin = attrs.get(ATTR_COLOR_TEMP_KELVIN)
        self._attr_min_color_temp_kelvin = attrs.get(ATTR_MIN_COLOR_TEMP_KELVIN)
        self._attr_max_color_temp_kelvin = attrs.get(ATTR_MAX_COLOR_TEMP_KELVIN)
        self._attr_effect_list = attrs.get(ATTR_EFFECT_LIST)
        self._attr_effect = attrs.get(ATTR_EFFECT)

        color_mode = attrs.get(ATTR_COLOR_MODE)
        if (supported := attrs.get(ATTR_SUPPORTED_COLOR_MODES)) is not None:
            self._attr_supported_color_modes = set(supported)
            if color_mode is None:
                # Some lights omit color_mode from their state; fall back to the
                # first supported mode so HA's on-state validation passes.
                self._attr_color_mode = (
                    next(iter(self._attr_supported_color_modes))
                    if len(self._attr_supported_color_modes) == 1
                    else ColorMode.UNKNOWN
                )
            else:
                self._attr_color_mode = color_mode
        elif color_mode is not None:
            self._attr_color_mode = color_mode
        self._attr_supported_features = (
            LightEntityFeature(0)
            if (features := attrs.get("supported_features")) is None
            else LightEntityFeature(features)
        )

    def _build_name(self) -> str | None:
        """Return the entity name built from the controlled light.

        The suffix tells the virtual light apart from the controlled light it
        mirrors. When the controlled light has no friendly name yet, ``None``
        is returned so the caller can fall back to the entity id.
        """
        light_state = self._hass.states.get(self._control_light_entity_id)
        if light_state is None:
            return None
        friendly_name = light_state.attributes.get(ATTR_FRIENDLY_NAME)
        if not friendly_name:
            return None
        return f"{friendly_name}{self._name_suffix}"

    @callback
    def _update_name(self) -> None:
        """Refresh the entity name from the controlled light.

        The name is only refreshed while it was never derived from a
        controlled light, so a name the user set in the registry is kept.
        """
        if self._name_from_controlled_light:
            return

        name = self._build_name()
        if name is None:
            return

        self._attr_name = name
        self._name_from_controlled_light = True

        # The controlled light may only have reported its friendly name after
        # the entity was added; the registry name has to follow.
        if self.registry_entry is not None:
            self._apply_registry_name()

    async def _restart_timer(self) -> None:
        """Restart the configured auto-close timer, if any."""
        if not self._timer_id:
            return

        await self._hass.services.async_call(
            timer_domain.DOMAIN,
            timer_domain.SERVICE_CANCEL,
            {ATTR_ENTITY_ID: self._timer_id},
            blocking=True,
            context=self._context,
        )
        await self._hass.services.async_call(
            timer_domain.DOMAIN,
            timer_domain.SERVICE_START,
            {ATTR_ENTITY_ID: self._timer_id},
            blocking=True,
            context=self._context,
        )

    def _switch_is_on(self, switch_id: str) -> bool:
        """Return whether the switch reports "on"."""
        state = self._hass.states.get(switch_id)
        return state is not None and state.state == STATE_ON

    async def _await_switch_power(self) -> None:
        """Wait until the switches report "on" before the light is turned on.

        A switch that powers a light needs a moment to actually energize it.
        The light behind it can be unavailable during that window, so turning
        it on too early loses the command. This waits for the switches to
        report "on" and gives up after the configured timeout, so a switch
        that never reports "on" cannot block the light forever.
        """
        pending_switches = {
            switch_id for switch_id in self._switch_entity_ids if not self._switch_is_on(switch_id)
        }
        if not pending_switches:
            return

        _LOGGER.debug(
            "Waiting for switches to report on before turning on %s: %s",
            self._control_light_entity_id,
            sorted(pending_switches),
        )

        event = asyncio.Event()

        @callback
        def _switch_reached_on(change: Event[EventStateChangedData]) -> None:
            """Mark the wait as done once every switch reports "on"."""
            entity_id = change.data["entity_id"]
            if entity_id not in pending_switches:
                return
            pending_switches.discard(entity_id)
            if not pending_switches:
                event.set()

        unsub = async_track_state_change_event(
            self._hass, list(self._switch_entity_ids), _switch_reached_on
        )

        try:
            async with asyncio.timeout(self._power_timeout):
                await event.wait()
        except TimeoutError:
            _LOGGER.warning(
                "Switches did not report on within %s seconds. Switches still off: %s",
                self._power_timeout,
                sorted(pending_switches),
            )
        finally:
            unsub()

    def _control_light_is_on(self) -> bool:
        """Return whether the controlled light reports "on"."""
        state = self._hass.states.get(self._control_light_entity_id)
        return state is not None and state.state == STATE_ON

    async def _turn_on_controlled_light(self, service_data: dict[str, Any]) -> bool:
        """Turn the controlled light on, retrying while the call fails.

        A light that is not ready yet does not necessarily fail: Home
        Assistant drops service calls to an unavailable entity without raising
        an error. The command is sent again while the call keeps failing, and
        also while the light does not report "on" yet.

        The light is expected to report "on" only when it was off before. A
        light that was already on stays on, so its state is not a sign that
        the command was lost.
        """
        deadline = self._hass.loop.time() + self._power_timeout
        attempt = 0
        was_on = self._control_light_is_on()

        while True:
            attempt += 1
            try:
                await self._hass.services.async_call(
                    light_domain.DOMAIN,
                    light_domain.SERVICE_TURN_ON,
                    service_data,
                    blocking=True,
                    context=self._context,
                )
            except Exception as err:
                remaining = deadline - self._hass.loop.time()
                if remaining <= 0:
                    _LOGGER.error(
                        "Could not turn on %s after %s attempts: %s",
                        self._control_light_entity_id,
                        attempt,
                        err,
                    )
                    return False

                _LOGGER.warning(
                    "Turning on %s failed (attempt %s): %s. Retrying in %s seconds.",
                    self._control_light_entity_id,
                    attempt,
                    err,
                    RETRY_DELAY,
                )
                await asyncio.sleep(RETRY_DELAY)
                continue

            # The call did not fail, but the light may not have taken the
            # command yet: it still reports "off" or is unavailable. The
            # command is sent again until the light reports "on".
            if was_on or self._control_light_is_on():
                if attempt > 1:
                    _LOGGER.debug(
                        "Turned on %s on attempt %s", self._control_light_entity_id, attempt
                    )
                return True

            remaining = deadline - self._hass.loop.time()
            if remaining <= 0:
                _LOGGER.error(
                    "Could not turn on %s after %s attempts: the light did not report on",
                    self._control_light_entity_id,
                    attempt,
                )
                return False

            _LOGGER.warning(
                "Turning on %s did not take effect (attempt %s): the light still reports %s. "
                "Retrying in %s seconds.",
                self._control_light_entity_id,
                attempt,
                self._control_light_state(),
                RETRY_DELAY,
            )
            await asyncio.sleep(RETRY_DELAY)

    def _control_light_state(self) -> str:
        """Return the state the controlled light reports."""
        state = self._hass.states.get(self._control_light_entity_id)
        return state.state if state is not None else "unknown"

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Turn the virtual light on by energizing switches and the controlled light."""
        service_data = {key: value for key, value in kwargs.items() if key in FORWARDED_ATTRIBUTES}
        service_data[ATTR_ENTITY_ID] = self._control_light_entity_id

        off_switches = [
            switch_id
            for switch_id in self._switch_entity_ids
            if (state := self._hass.states.get(switch_id)) is not None and state.state == STATE_OFF
        ]

        await self._hass.services.async_call(
            switch_domain.DOMAIN,
            switch_domain.SERVICE_TURN_ON,
            {ATTR_ENTITY_ID: off_switches},
            blocking=True,
            context=self._context,
        )

        if self._wait_for_power:
            await self._await_switch_power()

        if not await self._turn_on_controlled_light(service_data):
            return

        await self._restart_timer()

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Turn the virtual light off by switching the controlled light off."""
        data: dict[str, Any] = {ATTR_ENTITY_ID: self._control_light_entity_id}
        if ATTR_TRANSITION in kwargs:
            data[ATTR_TRANSITION] = kwargs[ATTR_TRANSITION]

        await self._hass.services.async_call(
            light_domain.DOMAIN,
            light_domain.SERVICE_TURN_OFF,
            data,
            blocking=True,
            context=self._context,
        )
        await self._restart_timer()
