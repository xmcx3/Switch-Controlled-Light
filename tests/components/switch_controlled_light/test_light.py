"""Test the Switch Controlled Light light platform."""

from __future__ import annotations

import asyncio
from typing import Any, ClassVar

import pytest
from homeassistant import config_entries
from homeassistant.components.light import (
    ATTR_BRIGHTNESS,
    ATTR_HS_COLOR,
    ColorMode,
    LightEntity,
)
from homeassistant.components.light import (
    DOMAIN as LIGHT_DOMAIN,
)
from homeassistant.components.switch import DOMAIN as SWITCH_DOMAIN
from homeassistant.components.timer import DOMAIN as TIMER_DOMAIN
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import (
    ATTR_ENTITY_ID,
    CONF_NAME,
    SERVICE_TURN_OFF,
    SERVICE_TURN_ON,
    STATE_OFF,
    STATE_ON,
)
from homeassistant.core import Event, HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity_registry import RegistryEntryHider
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import MockConfigEntry

try:
    from homeassistant.components.switch_controlled_light import (
        async_migrate_entry as migrate_entry,
    )
    from homeassistant.components.switch_controlled_light.const import (
        CONF_CLOSE_TIMER,
        CONF_CONTROL_LIGHTS,
        CONF_HIDE_CONTROL_LIGHT,
        CONF_NAME_SUFFIX,
        CONF_POWER_TIMEOUT,
        CONF_PRE_POWER_SENSOR,
        CONF_SWITCHES,
        CONF_WAIT_FOR_POWER,
        DEFAULT_NAME_SUFFIX,
        DOMAIN,
        SUBENTRY_TYPE_EDIT_LIGHTS,
        SUBENTRY_TYPE_LIGHT,
    )
except ImportError:
    from custom_components.switch_controlled_light import (
        async_migrate_entry as migrate_entry,
    )
    from custom_components.switch_controlled_light.const import (
        CONF_CLOSE_TIMER,
        CONF_CONTROL_LIGHTS,
        CONF_HIDE_CONTROL_LIGHT,
        CONF_NAME_SUFFIX,
        CONF_POWER_TIMEOUT,
        CONF_PRE_POWER_SENSOR,
        CONF_SWITCHES,
        CONF_WAIT_FOR_POWER,
        DEFAULT_NAME_SUFFIX,
        DOMAIN,
        SUBENTRY_TYPE_EDIT_LIGHTS,
        SUBENTRY_TYPE_LIGHT,
    )

pytestmark = pytest.mark.usefixtures("hass_states")


@pytest.fixture
async def hass_states(hass: HomeAssistant) -> None:
    """Register entities used by the test fixtures.

    The controlled lights are registered WITHOUT a device, which is the
    supported no-device case: the virtual light then has no device either.
    Device-backed variants register their own controlled light and device
    inside the test.
    """
    hass.states.async_set("switch.kitchen_a", STATE_ON, {"friendly_name": "A"})
    hass.states.async_set("switch.kitchen_b", STATE_OFF, {"friendly_name": "B"})
    hass.states.async_set("timer.kitchen_auto_off", "idle")

    registry = er.async_get(hass)
    registry.async_get_or_create(domain="switch", platform="test", unique_id="a")
    registry.async_get_or_create(domain="switch", platform="test", unique_id="b")
    registry.async_get_or_create(
        domain="light",
        platform="test",
        unique_id="c",
        suggested_object_id="kitchen_ceiling",
    )
    registry.async_get_or_create(
        domain="light",
        platform="test",
        unique_id="d",
        suggested_object_id="living_room_ceiling",
    )
    registry.async_get_or_create(domain="timer", platform="test", unique_id="t")

    # The controlled light state has to live on the entity id the registry
    # actually assigned, otherwise the virtual light never finds its
    # friendly_name and falls back to the controlled entity id.
    kitchen_ceiling = registry.async_get_entity_id("light", "test", "c")
    assert kitchen_ceiling is not None
    hass.states.async_set(
        kitchen_ceiling,
        STATE_ON,
        {
            ATTR_BRIGHTNESS: 200,
            ATTR_HS_COLOR: (30.0, 50.0),
            "color_mode": "hs",
            "supported_color_modes": ["hs"],
            "supported_features": 0,
            "friendly_name": "Kitchen Ceiling",
        },
    )
    living_room_ceiling = registry.async_get_entity_id("light", "test", "d")
    assert living_room_ceiling is not None
    hass.states.async_set(
        living_room_ceiling,
        STATE_ON,
        {
            ATTR_BRIGHTNESS: 80,
            "color_mode": "brightness",
            "supported_color_modes": ["brightness"],
            "supported_features": 0,
            "friendly_name": "Living Room Ceiling",
        },
    )


def _controlled_light(entity_id: str, *, hide: bool = True, main_entity: bool = True) -> dict:
    """Build a version 3 controlled light option."""
    return {"entity_id": entity_id, "hide": hide, "main_entity": main_entity}


def _v2_subentry(
    control_lights: str | list[str],
    title: str,
    *,
    hide: bool = True,
    unique_id: str | None = None,
) -> dict:
    """Build a version 2 ``light`` subentry payload for ``MockConfigEntry``."""
    lights = [control_lights] if isinstance(control_lights, str) else list(control_lights)
    return {
        "data": {CONF_CONTROL_LIGHTS: lights, CONF_HIDE_CONTROL_LIGHT: hide},
        "subentry_type": SUBENTRY_TYPE_LIGHT,
        "title": title,
        "unique_id": unique_id if unique_id is not None else "|".join(lights),
    }


async def _register_controlled_light_with_device(
    hass: HomeAssistant,
    *,
    entity_name: str = "Bedroom Ceiling",
    unique_id: str = "e",
    suggested_object_id: str = "bedroom_ceiling",
    config_entry_id: str = "hue_entry",
    identifier: str = "bulb1",
    device_name: str = "Hue Bulb",
) -> tuple[str, str]:
    """Register a controlled light attached to a device of another integration.

    Returns ``(entity_id, device_id)``. The device belongs to a separate
    ``hue`` config entry, so it behaves like a real bulb's device.
    """
    other_entry = MockConfigEntry(domain="hue", data={}, entry_id=config_entry_id)
    other_entry.add_to_hass(hass)

    device = dr.async_get(hass).async_get_or_create(
        config_entry_id=config_entry_id,
        identifiers={("hue", identifier)},
        name=device_name,
    )

    registry = er.async_get(hass)
    registry.async_get_or_create(
        domain="light",
        platform="test",
        unique_id=unique_id,
        device_id=device.id,
        suggested_object_id=suggested_object_id,
    )
    entity_id = registry.async_get_entity_id("light", "test", unique_id)
    assert entity_id is not None
    hass.states.async_set(
        entity_id,
        STATE_ON,
        {
            ATTR_BRIGHTNESS: 120,
            "color_mode": "brightness",
            "supported_color_modes": ["brightness"],
            "supported_features": 0,
            "friendly_name": entity_name,
        },
    )
    return entity_id, device.id


async def _setup_entry(
    hass: HomeAssistant,
    control_lights: list[dict] | None = None,
    *,
    options: dict | None = None,
) -> MockConfigEntry:
    """Add a version 3 config entry and let the integration set itself up."""
    entry_options: dict = {
        CONF_NAME: "Kitchen",
        CONF_SWITCHES: ["switch.kitchen_a", "switch.kitchen_b"],
        CONF_CLOSE_TIMER: "timer.kitchen_auto_off",
        CONF_CONTROL_LIGHTS: (
            [_controlled_light("light.kitchen_ceiling")]
            if control_lights is None
            else control_lights
        ),
    }
    if options:
        entry_options.update(options)
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={},
        options=entry_options,
        entry_id="test_entry",
        version=3,
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.LOADED
    return entry


def _v2_entry(
    *,
    entry_id: str = "test_entry",
    subentries: list[dict] | None = None,
    options: dict | None = None,
) -> MockConfigEntry:
    """Build a version 2 config entry with light subentries."""
    entry_options: dict = {
        CONF_NAME: "Kitchen",
        CONF_SWITCHES: ["switch.kitchen_a", "switch.kitchen_b"],
        CONF_CLOSE_TIMER: "timer.kitchen_auto_off",
    }
    if options:
        entry_options.update(options)
    return MockConfigEntry(
        domain=DOMAIN,
        data={},
        options=entry_options,
        subentries_data=(
            [_v2_subentry("light.kitchen_ceiling", "Kitchen")] if subentries is None else subentries
        ),
        entry_id=entry_id,
        version=2,
    )


def _virtual_entity_id(
    registry: er.EntityRegistry,
    entry: MockConfigEntry,
    control_light: str,
) -> str | None:
    """Return the entity id of the virtual light mirroring ``control_light``."""
    return registry.async_get_entity_id("light", DOMAIN, f"{entry.entry_id}_{control_light}")


def _record_service_calls(hass: HomeAssistant) -> list[dict]:
    """Subscribe to every call_service event so we can inspect forwarded calls."""
    calls: list[dict] = []

    async def listener(event: Event) -> None:
        calls.append(event.data)

    hass.bus.async_listen("call_service", listener)
    return calls


async def _edit_lights(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    *,
    add: list[str] | None = None,
    remove: list[str] | None = None,
    hide: bool = True,
) -> dict:
    """Run the "edit controlled lights" menu item of the config entry.

    The form holds the final set of controlled lights, so the current lights
    are kept unless they are removed explicitly.
    """
    result = await hass.config_entries.subentries.async_init(
        (entry.entry_id, SUBENTRY_TYPE_EDIT_LIGHTS),
        context={"source": config_entries.SOURCE_USER},
    )
    assert result["type"] == FlowResultType.FORM
    assert result["step_id"] == "user"

    current = [light["entity_id"] for light in entry.options[CONF_CONTROL_LIGHTS]]
    selected = [*current, *add] if add is not None else current
    if remove is not None:
        selected = [entity_id for entity_id in selected if entity_id not in remove]

    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"],
        user_input={
            CONF_CONTROL_LIGHTS: selected,
            CONF_HIDE_CONTROL_LIGHT: hide,
        },
    )
    await hass.async_block_till_done()
    return result


async def test_state_mirrors_controlled_light(hass: HomeAssistant) -> None:
    """Both switches on ⇒ virtual light is on and mirrors the controlled light."""
    await _setup_entry(hass)
    hass.states.async_set("switch.kitchen_b", STATE_ON, {})
    await hass.async_block_till_done()

    state = hass.states.get("light.kitchen_ceiling_2")
    assert state is not None
    assert state.state == STATE_ON
    assert state.attributes[ATTR_BRIGHTNESS] == 200
    assert state.attributes[ATTR_HS_COLOR] == (30.0, 50.0)


async def test_state_off_when_any_switch_off(hass: HomeAssistant) -> None:
    """One of the required switches is off ⇒ virtual light reports off."""
    await _setup_entry(hass)
    state = hass.states.get("light.kitchen_ceiling_2")
    assert state is not None
    assert state.state == STATE_OFF


async def test_turn_on_turns_on_off_switches(hass: HomeAssistant) -> None:
    """Calling turn_on turns on any off switches (via service)."""
    await _setup_entry(hass)
    assert await async_setup_component(hass, SWITCH_DOMAIN, {})
    assert await async_setup_component(hass, TIMER_DOMAIN, {})
    await hass.async_block_till_done()

    calls = _record_service_calls(hass)

    await hass.services.async_call(
        LIGHT_DOMAIN,
        SERVICE_TURN_ON,
        {ATTR_ENTITY_ID: "light.kitchen_ceiling_2", ATTR_BRIGHTNESS: 100},
        blocking=True,
    )
    await hass.async_block_till_done()

    switch_on = [c for c in calls if c["domain"] == SWITCH_DOMAIN]
    assert len(switch_on) == 1
    targets = switch_on[0]["service_data"][ATTR_ENTITY_ID]
    assert "switch.kitchen_b" in targets
    assert "switch.kitchen_a" not in targets

    light_on = [
        c
        for c in calls
        if c["domain"] == LIGHT_DOMAIN
        and c["service_data"].get(ATTR_ENTITY_ID) == "light.kitchen_ceiling"
    ]
    assert len(light_on) == 1
    assert light_on[0]["service_data"][ATTR_BRIGHTNESS] == 100


async def test_turn_on_waits_for_switches_to_report_on(hass: HomeAssistant) -> None:
    """With wait_for_power the light is only turned on after the switches report on."""
    await _setup_entry(hass, options={CONF_WAIT_FOR_POWER: True})
    assert await async_setup_component(hass, SWITCH_DOMAIN, {})
    assert await async_setup_component(hass, TIMER_DOMAIN, {})
    await hass.async_block_till_done()

    # A switch that powers a light needs a moment to energize it. The test
    # switch does not flip its state on its own, so it stands in for a switch
    # that is slow to report "on".
    async def _slow_switch_turn_on(call: Any) -> None:
        """Accept the command without changing the switch state."""

    hass.services.async_register(
        SWITCH_DOMAIN,
        "turn_on",
        _slow_switch_turn_on,
    )

    calls = _record_service_calls(hass)

    task = hass.async_create_task(
        hass.services.async_call(
            LIGHT_DOMAIN,
            SERVICE_TURN_ON,
            {ATTR_ENTITY_ID: "light.kitchen_ceiling_2"},
            blocking=True,
        )
    )

    # Let the call reach the switch, but do not wait for the whole task: it
    # only finishes once the switches report "on".
    await asyncio.sleep(0)
    await asyncio.sleep(0)

    # The switches have not reported "on" yet, so the light must not be on.
    light_on = [
        c
        for c in calls
        if c["domain"] == LIGHT_DOMAIN
        and c["service"] == "turn_on"
        and c["service_data"].get(ATTR_ENTITY_ID) == "light.kitchen_ceiling"
    ]
    assert light_on == []

    # switch.kitchen_a is already on, switch.kitchen_b still has to report on.
    hass.states.async_set("switch.kitchen_b", STATE_ON, {})
    await task
    await hass.async_block_till_done()

    light_on = [
        c
        for c in calls
        if c["domain"] == LIGHT_DOMAIN
        and c["service"] == "turn_on"
        and c["service_data"].get(ATTR_ENTITY_ID) == "light.kitchen_ceiling"
    ]
    assert len(light_on) == 1


async def _register_controlled_light(
    hass: HomeAssistant,
    *,
    failures: int = 0,
    turns_on: bool = True,
) -> list[Any]:
    """Register the controlled light as a real light entity.

    The controlled light is a real light entity, so a failure happens inside
    the entity service machinery: the exception raised by the entity reaches
    the caller of ``light.turn_on``, which is what the retry has to catch.

    ``failures`` is the number of calls that fail before the light accepts the
    command. With ``turn_on`` false the light accepts the call but keeps
    reporting "off", which is the case of a command that never took effect.
    """
    attempts: list[Any] = []

    class ControlledLight(LightEntity):
        """A light whose turn on call can fail or have no effect."""

        _attr_should_poll = False
        _attr_is_on = False
        _attr_name = "Kitchen Ceiling"
        _attr_supported_color_modes: ClassVar[set[ColorMode]] = {ColorMode.ONOFF}
        _attr_color_mode = ColorMode.ONOFF

        async def async_turn_on(self, **kwargs: Any) -> None:
            """Fail the first calls, then succeed."""
            attempts.append(kwargs)
            if len(attempts) <= failures:
                raise RuntimeError("device unreachable")
            if turns_on:
                self._attr_is_on = True
                self.async_write_ha_state()

    entity = ControlledLight()
    entity.hass = hass
    entity.entity_id = "light.kitchen_ceiling"
    hass.states.async_set(
        entity.entity_id,
        STATE_OFF,
        {"friendly_name": "Kitchen Ceiling", "supported_color_modes": ["onoff"]},
    )

    # The entity is registered with the light platform, so the turn on
    # service reaches it and its exception propagates to the caller.
    component = hass.data["entity_components"][LIGHT_DOMAIN]
    component._entities[entity.entity_id] = entity
    for platform in component._platforms.values():
        platform.entities[entity.entity_id] = entity
        platform.domain_platform_entities[entity.entity_id] = entity
    return attempts


async def test_turn_on_retries_when_the_call_fails(hass: HomeAssistant) -> None:
    """A failing turn on call is caught and sent again."""
    await _setup_entry(hass, options={CONF_WAIT_FOR_POWER: True})
    assert await async_setup_component(hass, SWITCH_DOMAIN, {})
    assert await async_setup_component(hass, TIMER_DOMAIN, {})
    await hass.async_block_till_done()

    hass.states.async_set("switch.kitchen_b", STATE_ON, {})
    await hass.async_block_till_done()

    attempts = await _register_controlled_light(hass, failures=2)

    # The failure must not reach the caller: the retry swallows it.
    await hass.services.async_call(
        LIGHT_DOMAIN,
        SERVICE_TURN_ON,
        {ATTR_ENTITY_ID: "light.kitchen_ceiling_2"},
        blocking=True,
    )
    await hass.async_block_till_done()

    # The command was sent again until it worked.
    assert len(attempts) == 3


async def test_turn_on_gives_up_after_the_power_timeout(hass: HomeAssistant) -> None:
    """A turn on call that keeps failing is not retried forever."""
    await _setup_entry(
        hass,
        options={CONF_WAIT_FOR_POWER: True, CONF_POWER_TIMEOUT: 1},
    )
    assert await async_setup_component(hass, SWITCH_DOMAIN, {})
    assert await async_setup_component(hass, TIMER_DOMAIN, {})
    await hass.async_block_till_done()

    hass.states.async_set("switch.kitchen_b", STATE_ON, {})
    await hass.async_block_till_done()

    attempts = await _register_controlled_light(hass, failures=100)

    calls = _record_service_calls(hass)

    # The failure must not reach the caller even when the retry gives up.
    await hass.services.async_call(
        LIGHT_DOMAIN,
        SERVICE_TURN_ON,
        {ATTR_ENTITY_ID: "light.kitchen_ceiling_2"},
        blocking=True,
    )
    await hass.async_block_till_done()

    assert len(attempts) >= 1

    # The timer is not restarted for a command that never succeeded.
    timer_calls = [c for c in calls if c["domain"] == TIMER_DOMAIN]
    assert timer_calls == []


async def test_turn_on_retries_while_the_light_stays_off(hass: HomeAssistant) -> None:
    """A call that does not fail but does not take effect is sent again."""
    await _setup_entry(
        hass,
        options={CONF_WAIT_FOR_POWER: True, CONF_POWER_TIMEOUT: 3},
    )
    assert await async_setup_component(hass, SWITCH_DOMAIN, {})
    assert await async_setup_component(hass, TIMER_DOMAIN, {})
    await hass.async_block_till_done()

    hass.states.async_set("switch.kitchen_b", STATE_ON, {})
    await hass.async_block_till_done()

    # The call succeeds, but the light keeps reporting "off": the command
    # never reached it, so it has to be sent again.
    attempts = await _register_controlled_light(hass, turns_on=False)

    await hass.services.async_call(
        LIGHT_DOMAIN,
        SERVICE_TURN_ON,
        {ATTR_ENTITY_ID: "light.kitchen_ceiling_2"},
        blocking=True,
    )
    await hass.async_block_till_done()

    # The command was sent again while the light did not report "on".
    assert len(attempts) > 1


async def test_turn_on_stops_retrying_once_the_light_is_on(hass: HomeAssistant) -> None:
    """The retry stops as soon as the light reports "on"."""
    await _setup_entry(hass, options={CONF_WAIT_FOR_POWER: True})
    assert await async_setup_component(hass, SWITCH_DOMAIN, {})
    assert await async_setup_component(hass, TIMER_DOMAIN, {})
    await hass.async_block_till_done()

    hass.states.async_set("switch.kitchen_b", STATE_ON, {})
    await hass.async_block_till_done()

    attempts = await _register_controlled_light(hass, turns_on=True)

    await hass.services.async_call(
        LIGHT_DOMAIN,
        SERVICE_TURN_ON,
        {ATTR_ENTITY_ID: "light.kitchen_ceiling_2"},
        blocking=True,
    )
    await hass.async_block_till_done()

    # The light reported "on" right away, so the command was sent once.
    assert len(attempts) == 1


async def test_turn_on_does_not_retry_a_light_that_was_on(hass: HomeAssistant) -> None:
    """A light that was already on is not retried."""
    await _setup_entry(hass, options={CONF_WAIT_FOR_POWER: True})
    assert await async_setup_component(hass, SWITCH_DOMAIN, {})
    assert await async_setup_component(hass, TIMER_DOMAIN, {})
    await hass.async_block_till_done()

    hass.states.async_set("switch.kitchen_b", STATE_ON, {})
    await hass.async_block_till_done()

    attempts = await _register_controlled_light(hass, turns_on=False)

    # The light was already on, so its state is no sign that the command was
    # lost and the command is not sent again.
    hass.states.async_set("light.kitchen_ceiling", STATE_ON, {})
    await hass.async_block_till_done()

    await hass.services.async_call(
        LIGHT_DOMAIN,
        SERVICE_TURN_ON,
        {ATTR_ENTITY_ID: "light.kitchen_ceiling_2"},
        blocking=True,
    )
    await hass.async_block_till_done()

    assert len(attempts) == 1


async def test_turn_on_does_not_retry_a_successful_call(hass: HomeAssistant) -> None:
    """A call that works is not sent again."""
    await _setup_entry(hass, options={CONF_WAIT_FOR_POWER: True})
    assert await async_setup_component(hass, SWITCH_DOMAIN, {})
    assert await async_setup_component(hass, TIMER_DOMAIN, {})
    await hass.async_block_till_done()

    hass.states.async_set("switch.kitchen_b", STATE_ON, {})
    await hass.async_block_till_done()

    attempts = await _register_controlled_light(hass, failures=0)

    await hass.services.async_call(
        LIGHT_DOMAIN,
        SERVICE_TURN_ON,
        {ATTR_ENTITY_ID: "light.kitchen_ceiling_2"},
        blocking=True,
    )
    await hass.async_block_till_done()

    # One call, no retry: the retry does not depend on the light reporting
    # "on", only on the call failing.
    assert len(attempts) == 1


async def test_turn_on_without_wait_for_power_is_immediate(hass: HomeAssistant) -> None:
    """Without wait_for_power the light is turned on right away."""
    await _setup_entry(hass, options={CONF_WAIT_FOR_POWER: False})
    assert await async_setup_component(hass, SWITCH_DOMAIN, {})
    assert await async_setup_component(hass, TIMER_DOMAIN, {})
    await hass.async_block_till_done()

    calls = _record_service_calls(hass)

    await hass.services.async_call(
        LIGHT_DOMAIN,
        SERVICE_TURN_ON,
        {ATTR_ENTITY_ID: "light.kitchen_ceiling_2"},
        blocking=True,
    )
    await hass.async_block_till_done()

    light_on = [
        c
        for c in calls
        if c["domain"] == LIGHT_DOMAIN
        and c["service"] == "turn_on"
        and c["service_data"].get(ATTR_ENTITY_ID) == "light.kitchen_ceiling"
    ]
    assert len(light_on) == 1


async def test_turn_on_turns_light_on_after_power_timeout(hass: HomeAssistant) -> None:
    """A switch that never reports on must not block the light forever."""
    await _setup_entry(
        hass,
        options={CONF_WAIT_FOR_POWER: True, CONF_POWER_TIMEOUT: 1},
    )
    assert await async_setup_component(hass, SWITCH_DOMAIN, {})
    assert await async_setup_component(hass, TIMER_DOMAIN, {})
    await hass.async_block_till_done()

    calls = _record_service_calls(hass)

    await hass.services.async_call(
        LIGHT_DOMAIN,
        SERVICE_TURN_ON,
        {ATTR_ENTITY_ID: "light.kitchen_ceiling_2"},
        blocking=True,
    )
    await hass.async_block_till_done()

    light_on = [
        c
        for c in calls
        if c["domain"] == LIGHT_DOMAIN
        and c["service"] == "turn_on"
        and c["service_data"].get(ATTR_ENTITY_ID) == "light.kitchen_ceiling"
    ]
    assert len(light_on) == 1


async def test_timer_finished_keeps_switches_on_while_light_is_on(
    hass: HomeAssistant,
) -> None:
    """The timer does not cut power while the light is still on."""
    await _setup_entry(hass)
    assert await async_setup_component(hass, SWITCH_DOMAIN, {})
    assert await async_setup_component(hass, TIMER_DOMAIN, {})
    hass.states.async_set("switch.kitchen_b", STATE_ON, {})
    await hass.async_block_till_done()

    calls = _record_service_calls(hass)
    hass.bus.async_fire("timer.finished", {ATTR_ENTITY_ID: "timer.kitchen_auto_off"})
    await hass.async_block_till_done()

    assert not [c for c in calls if c["domain"] == SWITCH_DOMAIN and c["service"] == "turn_off"]


async def test_timer_finished_turns_switches_off_after_light_is_off(
    hass: HomeAssistant,
) -> None:
    """The timer turns the switches off once the light is off."""
    await _setup_entry(hass)
    assert await async_setup_component(hass, SWITCH_DOMAIN, {})
    assert await async_setup_component(hass, TIMER_DOMAIN, {})
    hass.states.async_set("switch.kitchen_b", STATE_ON, {})
    hass.states.async_set("light.kitchen_ceiling", STATE_OFF, {})
    await hass.async_block_till_done()

    calls = _record_service_calls(hass)
    hass.bus.async_fire("timer.finished", {ATTR_ENTITY_ID: "timer.kitchen_auto_off"})
    await hass.async_block_till_done()

    switch_off = [c for c in calls if c["domain"] == SWITCH_DOMAIN and c["service"] == "turn_off"]
    assert len(switch_off) == 1
    assert switch_off[0]["service_data"][ATTR_ENTITY_ID] == [
        "switch.kitchen_a",
        "switch.kitchen_b",
    ]


async def test_pre_power_turns_on_off_switches_and_restarts_timer(
    hass: HomeAssistant,
) -> None:
    """The trigger turns on the off switches and restarts the timer only."""
    await _setup_entry(hass, options={CONF_PRE_POWER_SENSOR: "binary_sensor.hall_motion"})
    assert await async_setup_component(hass, SWITCH_DOMAIN, {})
    assert await async_setup_component(hass, TIMER_DOMAIN, {})
    await hass.async_block_till_done()

    hass.states.async_set("binary_sensor.hall_motion", STATE_OFF)
    await hass.async_block_till_done()
    calls = _record_service_calls(hass)

    hass.states.async_set("binary_sensor.hall_motion", STATE_ON)
    await hass.async_block_till_done()

    switch_on = [c for c in calls if c["domain"] == SWITCH_DOMAIN and c["service"] == "turn_on"]
    assert len(switch_on) == 1
    assert switch_on[0]["service_data"][ATTR_ENTITY_ID] == ["switch.kitchen_b"]
    timer_calls = [c for c in calls if c["domain"] == TIMER_DOMAIN]
    assert [c["service"] for c in timer_calls] == ["cancel", "start"]
    # Pre-power only energizes the switches; the light itself stays off.
    assert not [c for c in calls if c["domain"] == LIGHT_DOMAIN]


async def test_pre_power_is_noop_when_all_switches_are_on(hass: HomeAssistant) -> None:
    """Nothing happens (not even a timer restart) when the switches are all on."""
    await _setup_entry(hass, options={CONF_PRE_POWER_SENSOR: "binary_sensor.hall_motion"})
    assert await async_setup_component(hass, SWITCH_DOMAIN, {})
    assert await async_setup_component(hass, TIMER_DOMAIN, {})
    await hass.async_block_till_done()

    hass.states.async_set("switch.kitchen_b", STATE_ON, {})
    hass.states.async_set("binary_sensor.hall_motion", STATE_OFF)
    await hass.async_block_till_done()
    calls = _record_service_calls(hass)

    hass.states.async_set("binary_sensor.hall_motion", STATE_ON)
    await hass.async_block_till_done()

    assert calls == []


async def test_pre_power_ignores_unavailable_and_on_to_off(hass: HomeAssistant) -> None:
    """Only an off→on transition triggers; unavailable→on and on→off do not."""
    await _setup_entry(hass, options={CONF_PRE_POWER_SENSOR: "binary_sensor.hall_motion"})
    assert await async_setup_component(hass, SWITCH_DOMAIN, {})
    assert await async_setup_component(hass, TIMER_DOMAIN, {})
    await hass.async_block_till_done()

    hass.states.async_set("binary_sensor.hall_motion", "unavailable")
    await hass.async_block_till_done()
    calls = _record_service_calls(hass)

    hass.states.async_set("binary_sensor.hall_motion", STATE_ON)
    await hass.async_block_till_done()
    assert calls == []

    hass.states.async_set("binary_sensor.hall_motion", STATE_OFF)
    await hass.async_block_till_done()
    calls.clear()

    hass.states.async_set("binary_sensor.hall_motion", STATE_ON)
    await hass.async_block_till_done()
    switch_on = [c for c in calls if c["domain"] == SWITCH_DOMAIN and c["service"] == "turn_on"]
    assert len(switch_on) == 1


async def test_pre_power_without_sensor_does_nothing(hass: HomeAssistant) -> None:
    """Without a configured trigger sensor, state changes do not pre-power."""
    await _setup_entry(hass)
    assert await async_setup_component(hass, SWITCH_DOMAIN, {})
    assert await async_setup_component(hass, TIMER_DOMAIN, {})
    await hass.async_block_till_done()

    hass.states.async_set("binary_sensor.hall_motion", STATE_OFF)
    await hass.async_block_till_done()
    calls = _record_service_calls(hass)
    hass.states.async_set("binary_sensor.hall_motion", STATE_ON)
    await hass.async_block_till_done()

    assert calls == []


async def test_turn_off_only_targets_controlled_light(hass: HomeAssistant) -> None:
    """Calling turn_off forwards to the controlled light; no switches are touched."""
    await _setup_entry(hass)
    assert await async_setup_component(hass, SWITCH_DOMAIN, {})
    assert await async_setup_component(hass, TIMER_DOMAIN, {})
    await hass.async_block_till_done()

    calls = _record_service_calls(hass)

    await hass.services.async_call(
        LIGHT_DOMAIN,
        SERVICE_TURN_OFF,
        {ATTR_ENTITY_ID: "light.kitchen_ceiling_2"},
        blocking=True,
    )
    await hass.async_block_till_done()

    switch_off = [c for c in calls if c["domain"] == SWITCH_DOMAIN]
    assert len(switch_off) == 0

    light_off = [
        c
        for c in calls
        if c["domain"] == LIGHT_DOMAIN
        and c["service"] == "turn_off"
        and c["service_data"].get(ATTR_ENTITY_ID) == "light.kitchen_ceiling"
    ]
    assert len(light_off) == 1

    timer_calls = [c for c in calls if c["domain"] == TIMER_DOMAIN]
    assert len(timer_calls) == 2  # cancel + start
    assert {c["service"] for c in timer_calls} == {"cancel", "start"}


async def test_multiple_controlled_lights_create_independent_lights(
    hass: HomeAssistant,
) -> None:
    """Each controlled light gets its own virtual entity without a subentry."""
    entry = await _setup_entry(
        hass,
        control_lights=[
            _controlled_light("light.kitchen_ceiling"),
            _controlled_light("light.living_room_ceiling"),
        ],
    )

    kitchen = hass.states.get("light.kitchen_ceiling_2")
    living_room = hass.states.get("light.living_room_ceiling_2")
    assert kitchen is not None
    assert living_room is not None
    # switch.kitchen_b is off, so both virtual lights are off initially.
    assert kitchen.state == STATE_OFF
    assert living_room.state == STATE_OFF

    registry = er.async_get(hass)
    kitchen_entry = registry.async_get("light.kitchen_ceiling_2")
    living_room_entry = registry.async_get("light.living_room_ceiling_2")
    assert kitchen_entry is not None
    assert living_room_entry is not None
    assert kitchen_entry.unique_id == "test_entry_light.kitchen_ceiling"
    assert living_room_entry.unique_id == "test_entry_light.living_room_ceiling"
    # Version 3 entities belong to the config entry directly, not a subentry.
    assert kitchen_entry.config_subentry_id is None
    assert living_room_entry.config_subentry_id is None
    assert kitchen_entry.entity_id == "light.kitchen_ceiling_2"
    assert living_room_entry.entity_id == "light.living_room_ceiling_2"

    # The fixture's controlled lights have no device, so the virtual lights do
    # not get one either (no device of their own is created).
    assert kitchen_entry.device_id is None
    assert living_room_entry.device_id is None
    assert not dr.async_entries_for_config_entry(dr.async_get(hass), entry.entry_id)

    # Both switches on; both virtual lights mirror their own controlled light.
    hass.states.async_set("switch.kitchen_b", STATE_ON, {})
    await hass.async_block_till_done()
    assert hass.states.get("light.kitchen_ceiling_2").state == STATE_ON
    assert hass.states.get("light.living_room_ceiling_2").state == STATE_ON

    # Turning off the living room light must not affect the kitchen light.
    hass.states.async_set("light.living_room_ceiling", STATE_OFF, {})
    await hass.async_block_till_done()
    assert hass.states.get("light.kitchen_ceiling_2").state == STATE_ON
    assert hass.states.get("light.living_room_ceiling_2").state == STATE_OFF


async def test_entry_with_several_lights_creates_one_virtual_light_each(
    hass: HomeAssistant,
) -> None:
    """One entry holding several controlled lights creates one virtual light each."""
    entry = await _setup_entry(
        hass,
        control_lights=[
            _controlled_light("light.kitchen_ceiling"),
            _controlled_light("light.living_room_ceiling"),
        ],
    )
    registry = er.async_get(hass)

    kitchen_id = _virtual_entity_id(registry, entry, "light.kitchen_ceiling")
    living_id = _virtual_entity_id(registry, entry, "light.living_room_ceiling")
    assert kitchen_id == "light.kitchen_ceiling_2"
    assert living_id == "light.living_room_ceiling_2"
    assert hass.states.get(kitchen_id) is not None
    assert hass.states.get(living_id) is not None

    kitchen_entry = registry.async_get(kitchen_id)
    living_entry = registry.async_get(living_id)
    assert kitchen_entry is not None
    assert living_entry is not None
    assert kitchen_entry.config_subentry_id is None
    assert living_entry.config_subentry_id is None
    assert kitchen_entry.device_id is None
    assert living_entry.device_id is None

    assert await async_setup_component(hass, SWITCH_DOMAIN, {})
    assert await async_setup_component(hass, TIMER_DOMAIN, {})
    await hass.async_block_till_done()

    calls = _record_service_calls(hass)
    await hass.services.async_call(
        LIGHT_DOMAIN,
        SERVICE_TURN_ON,
        {ATTR_ENTITY_ID: living_id},
        blocking=True,
    )
    await hass.async_block_till_done()

    light_calls = [
        c for c in calls if c["domain"] == LIGHT_DOMAIN and c["service"] == SERVICE_TURN_ON
    ]
    targets = [c["service_data"][ATTR_ENTITY_ID] for c in light_calls]
    assert "light.living_room_ceiling" in targets
    assert "light.kitchen_ceiling" not in targets


async def test_turn_on_targets_only_own_controlled_light(hass: HomeAssistant) -> None:
    """Turning on one virtual light forwards to its own controlled light only."""
    await _setup_entry(
        hass,
        control_lights=[
            _controlled_light("light.kitchen_ceiling"),
            _controlled_light("light.living_room_ceiling"),
        ],
    )
    assert await async_setup_component(hass, SWITCH_DOMAIN, {})
    assert await async_setup_component(hass, TIMER_DOMAIN, {})
    await hass.async_block_till_done()

    calls = _record_service_calls(hass)

    await hass.services.async_call(
        LIGHT_DOMAIN,
        SERVICE_TURN_ON,
        {ATTR_ENTITY_ID: "light.living_room_ceiling_2"},
        blocking=True,
    )
    await hass.async_block_till_done()

    light_calls = [
        c for c in calls if c["domain"] == LIGHT_DOMAIN and c["service"] == SERVICE_TURN_ON
    ]
    targets = [c["service_data"][ATTR_ENTITY_ID] for c in light_calls]
    assert "light.living_room_ceiling" in targets
    assert "light.kitchen_ceiling" not in targets


async def test_virtual_light_attaches_to_controlled_light_device(
    hass: HomeAssistant,
) -> None:
    """The virtual light lives on the device of the light it mirrors."""
    controlled, device_id = await _register_controlled_light_with_device(hass)
    entry = await _setup_entry(
        hass,
        control_lights=[_controlled_light(controlled)],
    )
    registry = er.async_get(hass)
    virtual_id = _virtual_entity_id(registry, entry, controlled)
    assert virtual_id is not None

    virtual = registry.async_get(virtual_id)
    assert virtual is not None
    assert virtual.device_id == device_id

    # The virtual light does not create a device of its own.
    assert not dr.async_entries_for_config_entry(dr.async_get(hass), entry.entry_id)


async def test_virtual_light_without_controlled_device_has_no_device(
    hass: HomeAssistant,
) -> None:
    """A controlled light without a device leaves the virtual light without one."""
    entry = await _setup_entry(hass)
    registry = er.async_get(hass)
    virtual_id = _virtual_entity_id(registry, entry, "light.kitchen_ceiling")
    assert virtual_id is not None
    virtual = registry.async_get(virtual_id)
    assert virtual is not None
    assert virtual.device_id is None


async def test_controlled_light_hidden_by_default(hass: HomeAssistant) -> None:
    """The controlled light is hidden by the integration by default."""
    await _setup_entry(hass)
    controlled = er.async_get(hass).async_get("light.kitchen_ceiling")
    assert controlled is not None
    assert controlled.hidden_by is RegistryEntryHider.INTEGRATION


async def test_hide_control_light_false_leaves_visible(hass: HomeAssistant) -> None:
    """``hide: False`` leaves the controlled light visible."""
    await _setup_entry(
        hass,
        control_lights=[_controlled_light("light.kitchen_ceiling", hide=False)],
    )
    controlled = er.async_get(hass).async_get("light.kitchen_ceiling")
    assert controlled is not None
    assert controlled.hidden_by is None


async def test_already_hidden_control_light_not_overridden(
    hass: HomeAssistant,
) -> None:
    """A light hidden by somebody else keeps its hiding reason."""
    registry = er.async_get(hass)
    registry.async_update_entity("light.kitchen_ceiling", hidden_by=RegistryEntryHider.USER)

    await _setup_entry(hass)

    controlled = registry.async_get("light.kitchen_ceiling")
    assert controlled is not None
    assert controlled.hidden_by is RegistryEntryHider.USER


async def test_display_name_is_friendly_name_plus_suffix(
    hass: HomeAssistant,
) -> None:
    """The virtual light is the main entity of the controlled light's device.

    The main entity of a device is shown with the name of the device instead
    of a name of its own.
    """
    controlled, device_id = await _register_controlled_light_with_device(
        hass, entity_name="Bedroom Ceiling"
    )
    entry = await _setup_entry(
        hass,
        control_lights=[_controlled_light(controlled)],
    )
    registry = er.async_get(hass)
    virtual_id = _virtual_entity_id(registry, entry, controlled)
    assert virtual_id is not None

    state = hass.states.get(virtual_id)
    assert state is not None
    assert state.name == "Hue Bulb"

    virtual = registry.async_get(virtual_id)
    assert virtual is not None
    assert virtual.device_id == device_id
    # An empty registry name marks the entity as the main entity of its device.
    assert virtual.name == ""


async def test_main_entity_can_be_turned_off(hass: HomeAssistant) -> None:
    """Without the main entity flag the virtual light keeps its own name.

    The virtual light shares the controlled light's (foreign) device, so the
    device name must not be prefixed to the entity name.
    """
    controlled, device_id = await _register_controlled_light_with_device(
        hass, entity_name="Bedroom Ceiling"
    )
    entry = await _setup_entry(
        hass,
        control_lights=[_controlled_light(controlled, main_entity=False)],
    )
    registry = er.async_get(hass)
    virtual_id = _virtual_entity_id(registry, entry, controlled)
    assert virtual_id is not None

    state = hass.states.get(virtual_id)
    assert state is not None
    assert state.name == f"Bedroom Ceiling{DEFAULT_NAME_SUFFIX}"
    assert not state.name.startswith("Hue Bulb")

    virtual = registry.async_get(virtual_id)
    assert virtual is not None
    assert virtual.device_id == device_id
    assert virtual.name == f"Bedroom Ceiling{DEFAULT_NAME_SUFFIX}"


async def test_main_entity_flag_can_be_toggled(hass: HomeAssistant) -> None:
    """Turning the flag off and on again follows with the name."""
    controlled, _ = await _register_controlled_light_with_device(
        hass, entity_name="Bedroom Ceiling"
    )
    entry = await _setup_entry(
        hass,
        control_lights=[_controlled_light(controlled)],
    )
    registry = er.async_get(hass)
    virtual_id = _virtual_entity_id(registry, entry, controlled)
    assert virtual_id is not None

    state = hass.states.get(virtual_id)
    assert state is not None
    assert state.name == "Hue Bulb"

    # Turning the flag off gives the entity its own name back.
    options = dict(entry.options)
    options[CONF_CONTROL_LIGHTS] = [_controlled_light(controlled, main_entity=False)]
    hass.config_entries.async_update_entry(entry, options=options)
    await hass.async_block_till_done()

    virtual = registry.async_get(virtual_id)
    assert virtual is not None
    assert virtual.name == f"Bedroom Ceiling{DEFAULT_NAME_SUFFIX}"
    state = hass.states.get(virtual_id)
    assert state is not None
    assert state.name == f"Bedroom Ceiling{DEFAULT_NAME_SUFFIX}"

    # Turning it back on makes the entity the main entity of the device again.
    options = dict(entry.options)
    options[CONF_CONTROL_LIGHTS] = [_controlled_light(controlled, main_entity=True)]
    hass.config_entries.async_update_entry(entry, options=options)
    await hass.async_block_till_done()

    virtual = registry.async_get(virtual_id)
    assert virtual is not None
    assert virtual.name == ""
    state = hass.states.get(virtual_id)
    assert state is not None
    assert state.name == "Hue Bulb"


async def test_main_entity_keeps_a_name_set_by_the_user(
    hass: HomeAssistant,
) -> None:
    """A name the user set in the registry is not overwritten."""
    controlled, _ = await _register_controlled_light_with_device(
        hass, entity_name="Bedroom Ceiling"
    )
    entry = await _setup_entry(
        hass,
        control_lights=[_controlled_light(controlled)],
    )
    registry = er.async_get(hass)
    virtual_id = _virtual_entity_id(registry, entry, controlled)
    assert virtual_id is not None

    registry.async_update_entity(virtual_id, name="My own name")
    await hass.async_block_till_done()

    # The name survives a reload of the entry.
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()

    virtual = registry.async_get(virtual_id)
    assert virtual is not None
    assert virtual.name == "My own name"


async def test_main_entity_applies_to_an_existing_entity(
    hass: HomeAssistant,
) -> None:
    """An entity created before the main entity flag became the main entity.

    The name of such an entity was written by the integration itself, so it is
    replaced when the entity becomes the main entity of its device.
    """
    controlled, _ = await _register_controlled_light_with_device(
        hass, entity_name="Bedroom Ceiling"
    )
    entry = await _setup_entry(
        hass,
        control_lights=[_controlled_light(controlled)],
    )
    registry = er.async_get(hass)
    virtual_id = _virtual_entity_id(registry, entry, controlled)
    assert virtual_id is not None

    # Simulate an entity of the previous version: a name written by the
    # integration, but no remembered name in the entity options.
    registry.async_update_entity(virtual_id, name=f"Bedroom Ceiling{DEFAULT_NAME_SUFFIX}")
    registry.async_update_entity_options(virtual_id, DOMAIN, {})
    await hass.async_block_till_done()

    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()

    virtual = registry.async_get(virtual_id)
    assert virtual is not None
    assert virtual.name == ""
    state = hass.states.get(virtual_id)
    assert state is not None
    assert state.name == "Hue Bulb"


async def test_main_entity_needs_a_device(hass: HomeAssistant) -> None:
    """A controlled light without a device keeps the own name of the entity."""
    entry = await _setup_entry(
        hass,
        control_lights=[_controlled_light("light.kitchen_ceiling")],
    )
    registry = er.async_get(hass)
    virtual_id = _virtual_entity_id(registry, entry, "light.kitchen_ceiling")
    assert virtual_id is not None

    virtual = registry.async_get(virtual_id)
    assert virtual is not None
    # Without a device there is no main entity, so the entity keeps its name.
    assert virtual.device_id is None
    assert virtual.name == f"Kitchen Ceiling{DEFAULT_NAME_SUFFIX}"

    state = hass.states.get(virtual_id)
    assert state is not None
    assert state.name == f"Kitchen Ceiling{DEFAULT_NAME_SUFFIX}"


async def test_custom_name_suffix_is_used(hass: HomeAssistant) -> None:
    """A configured name suffix replaces the default one."""
    await _setup_entry(hass, options={CONF_NAME_SUFFIX: "-Virtual"})
    state = hass.states.get("light.kitchen_ceiling_2")
    assert state is not None
    assert state.name == "Kitchen Ceiling-Virtual"


async def test_blank_name_suffix_falls_back_to_default(
    hass: HomeAssistant,
) -> None:
    """A blank configured suffix falls back to the default suffix."""
    await _setup_entry(hass, options={CONF_NAME_SUFFIX: "   "})
    state = hass.states.get("light.kitchen_ceiling_2")
    assert state is not None
    assert state.name == f"Kitchen Ceiling{DEFAULT_NAME_SUFFIX}"


async def test_add_light_menu_item_keeps_sibling_intact(
    hass: HomeAssistant,
) -> None:
    """Adding a controlled light must not touch another light's entity."""
    entry = await _setup_entry(hass)
    registry = er.async_get(hass)

    kitchen_entity = registry.async_get("light.kitchen_ceiling_2")
    assert kitchen_entity is not None
    kitchen_unique_id = kitchen_entity.unique_id
    assert kitchen_entity.config_subentry_id is None

    result = await _edit_lights(hass, entry, add=["light.living_room_ceiling"])
    assert result["type"] == FlowResultType.ABORT

    # The existing light keeps its entity and attribution.
    kitchen_entity = registry.async_get("light.kitchen_ceiling_2")
    assert kitchen_entity is not None
    assert kitchen_entity.unique_id == kitchen_unique_id
    assert kitchen_entity.config_subentry_id is None
    assert kitchen_entity.device_id is None

    # The new light gets its own virtual entity.
    living_entity = registry.async_get("light.living_room_ceiling_2")
    assert living_entity is not None
    assert living_entity.config_subentry_id is None
    assert living_entity.device_id is None

    # The new controlled light is hidden by default.
    controlled = registry.async_get("light.living_room_ceiling")
    assert controlled is not None
    assert controlled.hidden_by is RegistryEntryHider.INTEGRATION


async def test_options_flow_updates_and_reloads_entry(hass: HomeAssistant) -> None:
    """Options flow updates entry.options and reloads; controlled lights are kept."""
    entry = await _setup_entry(hass)
    controlled_lights = list(entry.options[CONF_CONTROL_LIGHTS])

    # A new switch we'll switch to; the original kitchen_b will be dropped.
    hass.states.async_set("switch.kitchen_c", STATE_OFF, {"friendly_name": "C"})
    registry = er.async_get(hass)
    registry.async_get_or_create(domain="switch", platform="test", unique_id="c")

    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["type"] == FlowResultType.FORM
    assert result["step_id"] == "init"

    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        user_input={
            CONF_SWITCHES: ["switch.kitchen_a", "switch.kitchen_c"],
        },
    )
    assert result["type"] == FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()

    # Entry options reflect the submission and the entry was reloaded cleanly.
    assert entry.options[CONF_SWITCHES] == ["switch.kitchen_a", "switch.kitchen_c"]
    assert CONF_CLOSE_TIMER not in entry.options
    assert entry.options[CONF_CONTROL_LIGHTS] == controlled_lights
    assert entry.subentries == {}
    assert entry.state is ConfigEntryState.LOADED

    # The virtual light now considers kitchen_c (off) instead of kitchen_b.
    # With kitchen_a on and kitchen_c off, the virtual light must be off.
    state = hass.states.get("light.kitchen_ceiling_2")
    assert state is not None
    assert state.state == STATE_OFF


async def test_remove_light_menu_item_removes_single_light(
    hass: HomeAssistant,
) -> None:
    """The remove menu item can remove one controlled light and unhides it."""
    entry = await _setup_entry(
        hass,
        control_lights=[
            _controlled_light("light.kitchen_ceiling"),
            _controlled_light("light.living_room_ceiling"),
        ],
    )

    registry = er.async_get(hass)
    living_entity = registry.async_get("light.living_room_ceiling_2")
    kitchen_entity = registry.async_get("light.kitchen_ceiling_2")
    assert living_entity is not None
    assert kitchen_entity is not None
    living_unique_id = living_entity.unique_id
    kitchen_unique_id = kitchen_entity.unique_id
    assert living_unique_id != kitchen_unique_id

    # Both controlled lights are hidden by the integration before deletion.
    assert (
        registry.async_get("light.living_room_ceiling").hidden_by is RegistryEntryHider.INTEGRATION
    )
    assert registry.async_get("light.kitchen_ceiling").hidden_by is RegistryEntryHider.INTEGRATION

    result = await _edit_lights(hass, entry, remove=["light.living_room_ceiling"])
    assert result["type"] == FlowResultType.ABORT

    assert hass.states.get("light.living_room_ceiling_2") is None
    assert hass.states.get("light.kitchen_ceiling_2") is not None
    assert entry.state is ConfigEntryState.LOADED
    assert entry.options[CONF_CONTROL_LIGHTS] == [_controlled_light("light.kitchen_ceiling")]
    # The removed controlled light is visible again, the other stays hidden.
    assert registry.async_get("light.living_room_ceiling").hidden_by is None
    assert registry.async_get("light.kitchen_ceiling").hidden_by is RegistryEntryHider.INTEGRATION
    # The menu items must not have created any subentry.
    assert entry.subentries == {}

    assert registry.async_get("light.living_room_ceiling_2") is None
    remaining_entry = registry.async_get("light.kitchen_ceiling_2")
    assert remaining_entry is not None
    # Deleting a sibling must not rename the remaining light.
    assert remaining_entry.entity_id == "light.kitchen_ceiling_2"
    assert remaining_entry.unique_id == kitchen_unique_id

    # Deleting the controlled light makes it visible again; the remaining one
    # stays hidden.
    assert registry.async_get("light.living_room_ceiling").hidden_by is None
    assert registry.async_get("light.kitchen_ceiling").hidden_by is RegistryEntryHider.INTEGRATION

    # The remaining light still works.
    hass.states.async_set("switch.kitchen_b", STATE_ON, {})
    await hass.async_block_till_done()
    assert hass.states.get("light.kitchen_ceiling_2").state == STATE_ON


async def test_existing_entity_id_is_preserved(hass: HomeAssistant) -> None:
    """An already registered entity keeps its entity id after reload."""
    entry = await _setup_entry(hass)
    registry = er.async_get(hass)
    original = registry.async_get("light.kitchen_ceiling_2")
    assert original is not None

    # Simulate the user renaming the entity (or the id created by an older
    # version, e.g. light.kitchen). Reloading must keep the registry id even
    # though the integration now suggests a different object id.
    registry.async_update_entity(original.entity_id, new_entity_id="light.my_kitchen")
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()

    assert hass.states.get("light.my_kitchen") is not None
    assert hass.states.get("light.kitchen_ceiling_2") is None
    preserved = registry.async_get("light.my_kitchen")
    assert preserved is not None
    assert preserved.unique_id == original.unique_id
    assert entry.state is ConfigEntryState.LOADED


async def test_migrate_v1_entry_to_v3(hass: HomeAssistant) -> None:
    """A version 1 entry is migrated all the way to version 3."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={},
        options={
            "name": "Kitchen",
            CONF_SWITCHES: ["switch.kitchen_a", "switch.kitchen_b"],
            CONF_CONTROL_LIGHTS: "light.kitchen_ceiling",
            CONF_CLOSE_TIMER: "timer.kitchen_auto_off",
        },
        entry_id="test_entry",
        version=1,
    )
    entry.add_to_hass(hass)

    # Simulate the entity registry entry created by the old single-light code.
    registry = er.async_get(hass)
    old_registry_entry = registry.async_get_or_create(
        domain="light",
        platform=DOMAIN,
        unique_id="test_entry_light.kitchen_ceiling",
        config_entry=entry,
        suggested_object_id="kitchen",
    )
    assert old_registry_entry.entity_id == "light.kitchen"

    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    assert entry.version == 3
    assert entry.minor_version == 1
    assert entry.state is ConfigEntryState.LOADED
    assert entry.options[CONF_SWITCHES] == ["switch.kitchen_a", "switch.kitchen_b"]
    assert entry.options[CONF_CLOSE_TIMER] == "timer.kitchen_auto_off"
    assert entry.options[CONF_CONTROL_LIGHTS] == [_controlled_light("light.kitchen_ceiling")]
    assert entry.subentries == {}

    # The existing registry entry was re-keyed instead of being duplicated and
    # its entity id is preserved.
    migrated_registry_entry = registry.async_get("light.kitchen")
    assert migrated_registry_entry is not None
    assert migrated_registry_entry.unique_id == "test_entry_light.kitchen_ceiling"
    assert migrated_registry_entry.config_subentry_id is None

    state = hass.states.get("light.kitchen")
    assert state is not None
    assert state.state == STATE_OFF


async def test_migrate_v1_without_controlled_light(hass: HomeAssistant) -> None:
    """Migration only moves what exists; no light is invented."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={},
        options={
            "name": "Kitchen",
            CONF_SWITCHES: ["switch.kitchen_a"],
        },
        entry_id="test_entry",
        version=1,
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    assert entry.version == 3
    assert entry.state is ConfigEntryState.LOADED
    assert entry.subentries == {}
    assert entry.options[CONF_CONTROL_LIGHTS] == []
    assert hass.states.get("light.kitchen") is None


async def test_migrate_v2_to_v3_converts_subentry_and_rekeys_entity(
    hass: HomeAssistant,
) -> None:
    """A version 2 entry becomes version 3; the entity id is preserved."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={},
        options={
            "name": "Kitchen",
            CONF_SWITCHES: ["switch.kitchen_a", "switch.kitchen_b"],
            CONF_CLOSE_TIMER: "timer.kitchen_auto_off",
        },
        subentries_data=[
            {
                "data": {CONF_CONTROL_LIGHTS: "light.kitchen_ceiling"},
                "subentry_type": SUBENTRY_TYPE_LIGHT,
                "title": "Kitchen",
                "unique_id": "light.kitchen_ceiling",
            }
        ],
        entry_id="test_entry",
        version=2,
    )
    entry.add_to_hass(hass)
    subentry_id = next(iter(entry.subentries))

    # The version 2 virtual light used ``{entry_id}_{subentry_id}`` as its
    # unique id. Its entity id must survive the re-keying.
    registry = er.async_get(hass)
    old_entity = registry.async_get_or_create(
        domain="light",
        platform=DOMAIN,
        unique_id=f"test_entry_{subentry_id}",
        config_entry=entry,
        config_subentry_id=subentry_id,
        suggested_object_id="kitchen",
    )
    assert old_entity.entity_id == "light.kitchen"

    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    assert entry.version == 3
    assert entry.state is ConfigEntryState.LOADED
    assert entry.subentries == {}
    assert entry.options[CONF_CONTROL_LIGHTS] == [_controlled_light("light.kitchen_ceiling")]

    migrated = registry.async_get("light.kitchen")
    assert migrated is not None
    assert migrated.entity_id == "light.kitchen"
    assert migrated.unique_id == "test_entry_light.kitchen_ceiling"
    assert migrated.config_subentry_id is None

    # The virtual light is live under its preserved entity id.
    assert hass.states.get("light.kitchen") is not None


async def test_migrate_v2_to_v3_moves_lights_to_options(hass: HomeAssistant) -> None:
    """A version 2 entry moves its subentry lights into options."""
    entry = _v2_entry(
        subentries=[
            _v2_subentry("light.kitchen_ceiling", "Kitchen", hide=True),
            _v2_subentry("light.living_room_ceiling", "Living Room", hide=False),
        ],
    )
    entry.add_to_hass(hass)
    registry = er.async_get(hass)

    old_entities: dict[str, str] = {}
    for subentry in entry.get_subentries_of_type(SUBENTRY_TYPE_LIGHT):
        control_light = subentry.data[CONF_CONTROL_LIGHTS][0]
        old = registry.async_get_or_create(
            domain="light",
            platform=DOMAIN,
            unique_id=f"test_entry_{subentry.subentry_id}_{control_light}",
            config_entry=entry,
            config_subentry_id=subentry.subentry_id,
            suggested_object_id=control_light.removeprefix("light."),
        )
        old_entities[control_light] = old.entity_id

    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    assert entry.version == 3
    assert entry.state is ConfigEntryState.LOADED
    assert entry.subentries == {}
    assert entry.options[CONF_CONTROL_LIGHTS] == [
        _controlled_light("light.kitchen_ceiling", hide=True),
        _controlled_light("light.living_room_ceiling", hide=False),
    ]

    for control_light, entity_id in old_entities.items():
        migrated = registry.async_get(entity_id)
        assert migrated is not None
        assert migrated.entity_id == entity_id
        assert migrated.unique_id == f"test_entry_{control_light}"
        assert migrated.config_subentry_id is None
        assert hass.states.get(entity_id) is not None

    # Visibility follows the per-light hide flag of the old subentries.
    assert registry.async_get("light.kitchen_ceiling").hidden_by is RegistryEntryHider.INTEGRATION
    assert registry.async_get("light.living_room_ceiling").hidden_by is None


async def test_migrate_v2_to_v3_merges_duplicate_controlled_lights(
    hass: HomeAssistant,
) -> None:
    """Duplicate lights across subentries are merged, keeping the first one."""
    entry = _v2_entry(
        subentries=[
            _v2_subentry("light.kitchen_ceiling", "First", hide=True),
            _v2_subentry("light.kitchen_ceiling", "Second", hide=False),
        ],
    )
    entry.add_to_hass(hass)
    registry = er.async_get(hass)

    old_entity_ids: list[str] = []
    for subentry in entry.get_subentries_of_type(SUBENTRY_TYPE_LIGHT):
        old = registry.async_get_or_create(
            domain="light",
            platform=DOMAIN,
            unique_id=f"test_entry_{subentry.subentry_id}_light.kitchen_ceiling",
            config_entry=entry,
            config_subentry_id=subentry.subentry_id,
            suggested_object_id=f"kitchen_{subentry.title.lower()}",
        )
        old_entity_ids.append(old.entity_id)

    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    assert entry.version == 3
    assert entry.subentries == {}
    assert entry.options[CONF_CONTROL_LIGHTS] == [
        _controlled_light("light.kitchen_ceiling", hide=True)
    ]

    # Only one virtual light remains for the duplicated controlled light.
    entity_ids = [
        entity.entity_id
        for entity in registry.entities.get_entries_for_config_entry_id(entry.entry_id)
    ]
    assert len(entity_ids) == 1
    only_entity = registry.async_get(entity_ids[0])
    assert only_entity is not None
    assert only_entity.unique_id == "test_entry_light.kitchen_ceiling"
    assert only_entity.entity_id == old_entity_ids[0]
    assert registry.async_get(old_entity_ids[1]) is None


async def test_migrate_v2_to_v3_moves_to_controlled_device_and_removes_old_device(
    hass: HomeAssistant,
) -> None:
    """A version 2 virtual light moves to the controlled light's device.

    The device the integration created before is empty afterwards and is
    removed; the controlled light's own device is not touched.
    """
    controlled, device_id = await _register_controlled_light_with_device(hass)

    entry = MockConfigEntry(
        domain=DOMAIN,
        data={},
        options={
            "name": "Kitchen",
            CONF_SWITCHES: ["switch.kitchen_a"],
            CONF_CLOSE_TIMER: "timer.kitchen_auto_off",
        },
        subentries_data=[
            {
                "data": {
                    CONF_CONTROL_LIGHTS: controlled,
                    CONF_HIDE_CONTROL_LIGHT: True,
                },
                "subentry_type": SUBENTRY_TYPE_LIGHT,
                "title": "Bedroom",
                "unique_id": controlled,
            }
        ],
        entry_id="test_entry",
        version=2,
    )
    entry.add_to_hass(hass)
    subentry_id = next(iter(entry.subentries))

    dev_reg = dr.async_get(hass)
    registry = er.async_get(hass)
    # The device the integration used to create for a light.
    old_device = dev_reg.async_get_or_create(
        config_entry_id=entry.entry_id,
        identifiers={(DOMAIN, entry.entry_id)},
        name="Kitchen",
    )
    old_entity = registry.async_get_or_create(
        domain="light",
        platform=DOMAIN,
        unique_id=f"test_entry_{subentry_id}",
        config_entry=entry,
        config_subentry_id=subentry_id,
        device_id=old_device.id,
        suggested_object_id="bedroom_ceiling",
    )
    assert old_entity.device_id == old_device.id

    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.LOADED

    virtual_id = _virtual_entity_id(registry, entry, controlled)
    assert virtual_id is not None
    virtual = registry.async_get(virtual_id)
    assert virtual is not None
    # The virtual light moved onto the controlled light's device.
    assert virtual.device_id == device_id
    # The old device is gone, the controlled light's device is not.
    assert dev_reg.async_get(old_device.id) is None
    assert dev_reg.async_get(device_id) is not None


async def test_migrate_v2_to_v3_removes_the_per_subentry_device(
    hass: HomeAssistant,
) -> None:
    """The device version 2 created for a light is removed after the migration.

    The virtual light is registered on the controlled light's device right
    away, so it never moves off the device the integration created before.
    That device would stay behind as an empty shell.
    """
    controlled, device_id = await _register_controlled_light_with_device(hass)

    entry = MockConfigEntry(
        domain=DOMAIN,
        data={},
        options={
            CONF_NAME: "Kitchen",
            CONF_SWITCHES: ["switch.kitchen_a"],
            CONF_CLOSE_TIMER: "timer.kitchen_auto_off",
        },
        subentries_data=[
            {
                "data": {CONF_CONTROL_LIGHTS: controlled},
                "subentry_type": SUBENTRY_TYPE_LIGHT,
                "title": "Bedroom",
                "unique_id": controlled,
            }
        ],
        entry_id="test_entry",
        version=2,
    )
    entry.add_to_hass(hass)
    subentry_id = next(iter(entry.subentries))

    dev_reg = dr.async_get(hass)
    registry = er.async_get(hass)
    # The device version 2 created for this light.
    old_device = dev_reg.async_get_or_create(
        config_entry_id=entry.entry_id,
        identifiers={(DOMAIN, subentry_id)},
        name="Bedroom",
    )
    registry.async_get_or_create(
        domain="light",
        platform=DOMAIN,
        unique_id=f"test_entry_{subentry_id}",
        config_entry=entry,
        config_subentry_id=subentry_id,
        device_id=old_device.id,
        suggested_object_id="bedroom_ceiling",
    )

    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.LOADED

    # The empty device of the integration is gone, the device of the
    # controlled light is untouched.
    assert dev_reg.async_get(old_device.id) is None
    assert dev_reg.async_get(device_id) is not None
    assert not dr.async_entries_for_config_entry(dev_reg, entry.entry_id)


async def test_migration_is_idempotent(hass: HomeAssistant) -> None:
    """Migrating an already migrated entry leaves it untouched."""
    entry = await _setup_entry(hass)

    options = dict(entry.options)
    subentries = dict(entry.subentries)

    assert await migrate_entry(hass, entry) is True
    await hass.async_block_till_done()

    assert entry.version == 3
    assert dict(entry.options) == options
    assert dict(entry.subentries) == subentries


def _v1_entry(
    entry_id: str,
    name: str,
    switches: list[str],
    control_light: str,
    timer: str | None = None,
) -> MockConfigEntry:
    """Build a version 1 config entry with a single controlled light."""
    options: dict[str, object] = {
        CONF_NAME: name,
        CONF_SWITCHES: switches,
        CONF_CONTROL_LIGHTS: control_light,
    }
    if timer is not None:
        options[CONF_CLOSE_TIMER] = timer
    return MockConfigEntry(
        domain=DOMAIN,
        data={},
        options=options,
        entry_id=entry_id,
        title=name,
        version=1,
    )


async def _setup_v1_entries(hass: HomeAssistant, entries: list[MockConfigEntry]) -> None:
    """Add and set up version 1 entries concurrently, like HA startup does."""
    for entry in entries:
        entry.add_to_hass(hass)
    # Setting up the component makes HA set up every entry concurrently via
    # setup.py, which is the situation the merge logic has to survive.
    assert await async_setup_component(hass, DOMAIN, {})
    await hass.async_block_till_done()


async def test_migrate_merges_entries_with_same_switches_and_timer(
    hass: HomeAssistant,
) -> None:
    """Entries with the same switches and timer are merged into the smallest id."""
    primary_entry = _v1_entry(
        "aaa_entry",
        "Kitchen",
        ["switch.kitchen_a", "switch.kitchen_b"],
        "light.kitchen_ceiling",
        "timer.kitchen_auto_off",
    )
    duplicate_entry = _v1_entry(
        "bbb_entry",
        "Balcony",
        ["switch.kitchen_a", "switch.kitchen_b"],
        "light.living_room_ceiling",
        "timer.kitchen_auto_off",
    )

    await _setup_v1_entries(hass, [primary_entry, duplicate_entry])

    primary = hass.config_entries.async_get_entry("aaa_entry")
    assert primary is not None
    assert primary.version == 3
    assert hass.config_entries.async_get_entry("bbb_entry") is None

    assert primary.options[CONF_CONTROL_LIGHTS] == [
        _controlled_light("light.kitchen_ceiling"),
        _controlled_light("light.living_room_ceiling"),
    ]
    assert primary.subentries == {}
    # The primary entry's name wins.
    assert primary.options[CONF_NAME] == "Kitchen"

    registry = er.async_get(hass)
    entities = list(registry.entities.get_entries_for_config_entry_id("aaa_entry"))
    assert len(entities) == 2
    assert {entity.config_entry_id for entity in entities} == {"aaa_entry"}
    assert {entity.config_subentry_id for entity in entities} == {None}
    # The controlled lights have no device, so the virtual lights have none.
    assert {entity.device_id for entity in entities} == {None}

    # The duplicate entry and all of its registry entries are gone.
    assert not list(registry.entities.get_entries_for_config_entry_id("bbb_entry"))
    assert not dr.async_entries_for_config_entry(dr.async_get(hass), "bbb_entry")

    # Both lights are live and virtual ids follow their controlled lights.
    assert hass.states.get("light.kitchen_ceiling_2") is not None
    assert hass.states.get("light.living_room_ceiling_2") is not None
    assert primary.state is ConfigEntryState.LOADED


async def test_migrate_keeps_entries_with_different_timers(
    hass: HomeAssistant,
) -> None:
    """The same switches with different timers are different switch groups."""
    first = _v1_entry(
        "aaa_entry",
        "Kitchen",
        ["switch.kitchen_a", "switch.kitchen_b"],
        "light.kitchen_ceiling",
        "timer.kitchen_auto_off",
    )
    second = _v1_entry(
        "bbb_entry",
        "Kitchen",
        ["switch.kitchen_a", "switch.kitchen_b"],
        "light.living_room_ceiling",
        None,
    )

    await _setup_v1_entries(hass, [first, second])

    for entry_id in ("aaa_entry", "bbb_entry"):
        entry = hass.config_entries.async_get_entry(entry_id)
        assert entry is not None
        assert entry.version == 3
        assert len(entry.options[CONF_CONTROL_LIGHTS]) == 1


async def test_migrate_keeps_entries_with_different_switches(
    hass: HomeAssistant,
) -> None:
    """Different switch sets mean different switch groups."""
    first = _v1_entry(
        "aaa_entry",
        "Kitchen",
        ["switch.kitchen_a"],
        "light.kitchen_ceiling",
        "timer.kitchen_auto_off",
    )
    second = _v1_entry(
        "bbb_entry",
        "Kitchen",
        ["switch.kitchen_a", "switch.kitchen_b"],
        "light.living_room_ceiling",
        "timer.kitchen_auto_off",
    )

    await _setup_v1_entries(hass, [first, second])

    assert hass.config_entries.async_get_entry("aaa_entry") is not None
    assert hass.config_entries.async_get_entry("bbb_entry") is not None
    assert hass.config_entries.async_get_entry("aaa_entry").options[CONF_CONTROL_LIGHTS]
    assert hass.config_entries.async_get_entry("bbb_entry").options[CONF_CONTROL_LIGHTS]


async def test_migrate_merges_entries_when_switches_order_differs(
    hass: HomeAssistant,
) -> None:
    """Switch order is irrelevant; the switch sets are compared."""
    first = _v1_entry(
        "aaa_entry",
        "Kitchen",
        ["switch.kitchen_a", "switch.kitchen_b"],
        "light.kitchen_ceiling",
        "timer.kitchen_auto_off",
    )
    second = _v1_entry(
        "bbb_entry",
        "Kitchen",
        ["switch.kitchen_b", "switch.kitchen_a"],
        "light.living_room_ceiling",
        "timer.kitchen_auto_off",
    )

    await _setup_v1_entries(hass, [first, second])

    primary = hass.config_entries.async_get_entry("aaa_entry")
    assert primary is not None
    assert hass.config_entries.async_get_entry("bbb_entry") is None
    assert {light["entity_id"] for light in primary.options[CONF_CONTROL_LIGHTS]} == {
        "light.kitchen_ceiling",
        "light.living_room_ceiling",
    }


async def test_migrate_merge_keeps_primary_name(hass: HomeAssistant) -> None:
    """Entries with different names merge; the primary entry's name is kept."""
    first = _v1_entry(
        "aaa_entry",
        "Kitchen",
        ["switch.kitchen_a"],
        "light.kitchen_ceiling",
        "timer.kitchen_auto_off",
    )
    second = _v1_entry(
        "bbb_entry",
        "Living Room Group",
        ["switch.kitchen_a"],
        "light.living_room_ceiling",
        "timer.kitchen_auto_off",
    )

    await _setup_v1_entries(hass, [second, first])

    primary = hass.config_entries.async_get_entry("aaa_entry")
    assert primary is not None
    assert primary.title == "Kitchen"
    assert primary.options[CONF_NAME] == "Kitchen"
    assert hass.config_entries.async_get_entry("bbb_entry") is None
    assert len(primary.options[CONF_CONTROL_LIGHTS]) == 2


async def test_migrate_merge_skips_duplicate_controlled_light(
    hass: HomeAssistant,
) -> None:
    """Two entries controlling the same light merge without duplicates."""
    first = _v1_entry(
        "aaa_entry",
        "Kitchen",
        ["switch.kitchen_a"],
        "light.kitchen_ceiling",
        "timer.kitchen_auto_off",
    )
    second = _v1_entry(
        "bbb_entry",
        "Kitchen again",
        ["switch.kitchen_a"],
        "light.kitchen_ceiling",
        "timer.kitchen_auto_off",
    )

    await _setup_v1_entries(hass, [first, second])

    primary = hass.config_entries.async_get_entry("aaa_entry")
    assert primary is not None
    assert primary.version == 3
    assert hass.config_entries.async_get_entry("bbb_entry") is None
    assert primary.options[CONF_CONTROL_LIGHTS] == [_controlled_light("light.kitchen_ceiling")]
    entities = list(er.async_get(hass).entities.get_entries_for_config_entry_id("aaa_entry"))
    assert len(entities) == 1
    assert entities[0].entity_id == "light.kitchen_ceiling_2"


async def test_migrate_merge_is_idempotent(hass: HomeAssistant) -> None:
    """Running the migration again does not change an already merged entry."""
    first = _v1_entry(
        "aaa_entry",
        "Kitchen",
        ["switch.kitchen_a"],
        "light.kitchen_ceiling",
        "timer.kitchen_auto_off",
    )
    second = _v1_entry(
        "bbb_entry",
        "Balcony",
        ["switch.kitchen_a"],
        "light.living_room_ceiling",
        "timer.kitchen_auto_off",
    )

    await _setup_v1_entries(hass, [first, second])

    primary = hass.config_entries.async_get_entry("aaa_entry")
    assert primary is not None
    options = dict(primary.options)
    devices_before = {
        device.id
        for device in dr.async_entries_for_config_entry(dr.async_get(hass), primary.entry_id)
    }

    assert await migrate_entry(hass, primary) is True
    await hass.async_block_till_done()
    assert primary.version == 3
    assert dict(primary.options) == options
    assert {
        device.id
        for device in dr.async_entries_for_config_entry(dr.async_get(hass), primary.entry_id)
    } == devices_before

    assert await hass.config_entries.async_reload(primary.entry_id)
    await hass.async_block_till_done()
    assert dict(primary.options) == options


async def test_legacy_empty_shared_device_is_removed(hass: HomeAssistant) -> None:
    """The empty shared device from older versions is removed on setup."""
    controlled, controlled_device_id = await _register_controlled_light_with_device(hass)
    entry = await _setup_entry(
        hass,
        control_lights=[_controlled_light(controlled)],
    )
    dev_reg = dr.async_get(hass)
    ent_reg = er.async_get(hass)

    virtual_id = _virtual_entity_id(ent_reg, entry, controlled)
    assert virtual_id is not None
    virtual = ent_reg.async_get(virtual_id)
    assert virtual is not None
    assert virtual.device_id == controlled_device_id

    # The device an older version created for the whole config entry.
    legacy_device = dev_reg.async_get_or_create(
        config_entry_id=entry.entry_id,
        identifiers={(DOMAIN, entry.entry_id)},
        name="Kitchen",
    )

    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()

    assert dev_reg.async_get(legacy_device.id) is None
    # The device of the controlled light is not touched.
    virtual = ent_reg.async_get(virtual_id)
    assert virtual is not None
    assert virtual.device_id == controlled_device_id
    assert dev_reg.async_get(controlled_device_id) is not None

    # The cleanup is idempotent.
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert dev_reg.async_get(legacy_device.id) is None
    assert dev_reg.async_get(controlled_device_id) is not None


async def test_legacy_shared_device_with_entity_is_kept(hass: HomeAssistant) -> None:
    """A legacy device that still has an entity is never removed."""
    entry = await _setup_entry(hass)
    dev_reg = dr.async_get(hass)
    ent_reg = er.async_get(hass)

    legacy_device = dev_reg.async_get_or_create(
        config_entry_id=entry.entry_id,
        identifiers={(DOMAIN, entry.entry_id)},
        name="Kitchen",
    )
    legacy_entity = ent_reg.async_get_or_create(
        domain="light",
        platform="test",
        unique_id="legacy_entity",
        config_entry=entry,
        device_id=legacy_device.id,
    )

    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()

    assert dev_reg.async_get(legacy_device.id) is not None
    assert ent_reg.async_get(legacy_entity.entity_id) is not None
    assert ent_reg.async_get(legacy_entity.entity_id).device_id == legacy_device.id


async def test_remove_entry_clears_subentries_and_registries(
    hass: HomeAssistant,
) -> None:
    """Removing a config entry clears its entities and unhides its lights."""
    entry = await _setup_entry(
        hass,
        control_lights=[
            _controlled_light("light.kitchen_ceiling"),
            _controlled_light("light.living_room_ceiling"),
        ],
    )
    assert entry.subentries == {}

    ent_reg = er.async_get(hass)
    controlled_ids = ["light.kitchen_ceiling", "light.living_room_ceiling"]
    for controlled_id in controlled_ids:
        controlled = ent_reg.async_get(controlled_id)
        assert controlled is not None
        assert controlled.hidden_by is RegistryEntryHider.INTEGRATION

    entity_ids = ["light.kitchen_ceiling_2", "light.living_room_ceiling_2"]
    for entity_id in entity_ids:
        registry_entry = ent_reg.async_get(entity_id)
        assert registry_entry is not None
        # The fixture's controlled lights have no device.
        assert registry_entry.device_id is None

    result = await hass.config_entries.async_remove(entry.entry_id)
    await hass.async_block_till_done()

    assert result == {"require_restart": False}
    assert hass.config_entries.async_get_entry(entry.entry_id) is None
    assert entry.subentries == {}
    assert entry.state is ConfigEntryState.NOT_LOADED

    for entity_id in entity_ids:
        assert ent_reg.async_get(entity_id) is None
    # Removing the entry makes the controlled lights visible again.
    for controlled_id in controlled_ids:
        controlled = ent_reg.async_get(controlled_id)
        assert controlled is not None
        assert controlled.hidden_by is None
