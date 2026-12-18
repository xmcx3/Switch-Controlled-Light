"""Test the Switch Controlled Light config flow."""

from __future__ import annotations

from unittest.mock import AsyncMock

import pytest
from homeassistant import config_entries
from homeassistant.const import CONF_NAME
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity_registry import RegistryEntryHider

try:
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
        DEFAULT_POWER_TIMEOUT,
        DOMAIN,
        SUBENTRY_TYPE_EDIT_LIGHTS,
    )
except ImportError:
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
        DEFAULT_POWER_TIMEOUT,
        DOMAIN,
        SUBENTRY_TYPE_EDIT_LIGHTS,
    )

pytestmark = pytest.mark.usefixtures("mock_dependencies")


@pytest.fixture
async def mock_dependencies(hass: HomeAssistant) -> AsyncMock:
    """Register a few entities the config flow expects to pick.

    The controlled lights are registered WITHOUT a device. The no-device case
    keeps the virtual light off any device; device-backed behaviour is covered
    in ``test_light.py``.
    """
    hass.states.async_set("switch.kitchen", "off")
    hass.states.async_set("timer.kitchen_auto_off", "idle")

    registry = er.async_get(hass)
    registry.async_get_or_create(domain="switch", platform="test", unique_id="k1")
    registry.async_get_or_create(
        domain="light",
        platform="test",
        unique_id="l1",
        suggested_object_id="kitchen_ceiling",
    )
    registry.async_get_or_create(
        domain="light",
        platform="test",
        unique_id="l2",
        suggested_object_id="kitchen_lamp",
    )
    registry.async_get_or_create(domain="timer", platform="test", unique_id="t1")

    kitchen_ceiling = registry.async_get_entity_id("light", "test", "l1")
    assert kitchen_ceiling is not None
    hass.states.async_set(kitchen_ceiling, "off", {"friendly_name": "Kitchen Ceiling"})
    kitchen_lamp = registry.async_get_entity_id("light", "test", "l2")
    assert kitchen_lamp is not None
    hass.states.async_set(kitchen_lamp, "off", {"friendly_name": "Kitchen Lamp"})
    return AsyncMock()


async def _create_entry(hass: HomeAssistant) -> config_entries.ConfigEntry:
    """Create a config entry through the two-step user flow."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        user_input={
            CONF_NAME: "Kitchen",
            CONF_SWITCHES: ["switch.kitchen"],
            CONF_CLOSE_TIMER: "timer.kitchen_auto_off",
        },
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "light"

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        user_input={
            CONF_CONTROL_LIGHTS: ["light.kitchen_ceiling"],
            CONF_HIDE_CONTROL_LIGHT: True,
        },
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()

    return hass.config_entries.async_get_entry(result["result"].entry_id)


async def _run_edit_lights(hass: HomeAssistant, entry: config_entries.ConfigEntry) -> dict:
    """Open the "edit controlled lights" menu item of the config entry."""
    result = await hass.config_entries.subentries.async_init(
        (entry.entry_id, SUBENTRY_TYPE_EDIT_LIGHTS),
        context={"source": config_entries.SOURCE_USER},
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "user"
    return result


def _lights_input(entity_ids: list[str], **extra: object) -> dict:
    """Build the input of the controlled lights field."""
    return {CONF_CONTROL_LIGHTS: entity_ids, **extra}


async def test_show_user_form(hass: HomeAssistant) -> None:
    """The user step is rendered with the expected fields."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "user"
    assert CONF_CONTROL_LIGHTS not in result["data_schema"].schema


async def test_create_entry(hass: HomeAssistant) -> None:
    """Submitting the two steps creates the entry with the lights in options."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        user_input={
            CONF_NAME: "Kitchen",
            CONF_SWITCHES: ["switch.kitchen"],
            CONF_CLOSE_TIMER: "timer.kitchen_auto_off",
        },
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "light"

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        user_input={
            CONF_CONTROL_LIGHTS: ["light.kitchen_ceiling"],
            CONF_HIDE_CONTROL_LIGHT: True,
        },
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "Kitchen"
    # The optional suffix falls back to the default when not submitted, and so
    # do the power wait and its timeout.
    assert result["options"] == {
        CONF_NAME: "Kitchen",
        CONF_SWITCHES: ["switch.kitchen"],
        CONF_CLOSE_TIMER: "timer.kitchen_auto_off",
        CONF_NAME_SUFFIX: DEFAULT_NAME_SUFFIX,
        CONF_WAIT_FOR_POWER: True,
        CONF_POWER_TIMEOUT: DEFAULT_POWER_TIMEOUT,
        CONF_CONTROL_LIGHTS: [
            {
                "entity_id": "light.kitchen_ceiling",
                "hide": True,
                "main_entity": True,
            }
        ],
    }
    await hass.async_block_till_done()

    entry = hass.config_entries.async_get_entry(result["result"].entry_id)
    assert entry is not None
    assert entry.version == 3
    assert entry.subentries == {}
    assert hass.states.get("light.kitchen_ceiling_2") is not None
    # The controlled light is hidden by default.
    controlled = er.async_get(hass).async_get("light.kitchen_ceiling")
    assert controlled is not None
    assert controlled.hidden_by is RegistryEntryHider.INTEGRATION


async def test_pre_power_sensor_can_be_configured_and_cleared(
    hass: HomeAssistant,
) -> None:
    """The optional pre-power binary sensor is saved and can be removed again."""
    hass.states.async_set("binary_sensor.hall_motion", "off")

    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        user_input={
            CONF_NAME: "Kitchen",
            CONF_SWITCHES: ["switch.kitchen"],
            CONF_PRE_POWER_SENSOR: "binary_sensor.hall_motion",
        },
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        user_input={
            CONF_CONTROL_LIGHTS: ["light.kitchen_ceiling"],
            CONF_HIDE_CONTROL_LIGHT: True,
        },
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["options"][CONF_PRE_POWER_SENSOR] == "binary_sensor.hall_motion"
    await hass.async_block_till_done()

    entry = hass.config_entries.async_get_entry(result["result"].entry_id)
    assert entry is not None

    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["type"] is FlowResultType.FORM
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        user_input={
            CONF_SWITCHES: ["switch.kitchen"],
        },
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    assert CONF_PRE_POWER_SENSOR not in entry.options


async def test_light_step_requires_a_light(hass: HomeAssistant) -> None:
    """The second step rejects an empty light selection."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        user_input={
            CONF_NAME: "Kitchen",
            CONF_SWITCHES: ["switch.kitchen"],
        },
    )
    assert result["step_id"] == "light"

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        user_input={CONF_CONTROL_LIGHTS: []},
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "light"
    assert result["errors"] == {"base": "no_control_light"}


async def test_duplicate_aborted(hass: HomeAssistant) -> None:
    """Configuring the same combination twice aborts as already configured."""
    await _create_entry(hass)

    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        user_input={
            CONF_NAME: "Kitchen",
            CONF_SWITCHES: ["switch.kitchen"],
            CONF_CLOSE_TIMER: "timer.kitchen_auto_off",
        },
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"


async def test_add_second_controlled_light(hass: HomeAssistant) -> None:
    """A second controlled light can be added without disturbing the first."""
    entry = await _create_entry(hass)

    registry = er.async_get(hass)
    first_entity = registry.async_get("light.kitchen_ceiling_2")
    assert first_entity is not None
    first_unique_id = first_entity.unique_id
    assert first_entity.config_subentry_id is None

    result = await _run_edit_lights(hass, entry)
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"],
        user_input=_lights_input(["light.kitchen_ceiling", "light.kitchen_lamp"]),
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "lights_changed"
    await hass.async_block_till_done()

    assert len(entry.options[CONF_CONTROL_LIGHTS]) == 2
    assert hass.states.get("light.kitchen_lamp_2") is not None
    # Adding the second light must not disturb the first one.
    assert hass.states.get("light.kitchen_ceiling_2") is not None
    first_entity = registry.async_get("light.kitchen_ceiling_2")
    assert first_entity is not None
    assert first_entity.unique_id == first_unique_id
    assert first_entity.config_subentry_id is None
    # The controlled lights have no device, so neither virtual light has one.
    assert first_entity.device_id is None

    second_entity = registry.async_get("light.kitchen_lamp_2")
    assert second_entity is not None
    assert second_entity.config_subentry_id is None
    assert second_entity.device_id is None

    # The menu items must not have created any subentry.
    assert entry.subentries == {}


async def test_add_multiple_controlled_lights(hass: HomeAssistant) -> None:
    """The add menu item can add several controlled lights at once."""
    entry = await _create_entry(hass)

    registry = er.async_get(hass)
    registry.async_get_or_create(
        domain="light",
        platform="test",
        unique_id="l3",
        suggested_object_id="kitchen_spot",
    )
    spot = registry.async_get_entity_id("light", "test", "l3")
    assert spot is not None
    hass.states.async_set(spot, "off", {"friendly_name": "Kitchen Spot"})

    result = await _run_edit_lights(hass, entry)
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"],
        user_input=_lights_input(
            ["light.kitchen_ceiling", "light.kitchen_lamp", "light.kitchen_spot"],
            **{CONF_HIDE_CONTROL_LIGHT: False},
        ),
    )
    assert result["type"] is FlowResultType.ABORT
    await hass.async_block_till_done()

    assert entry.options[CONF_CONTROL_LIGHTS] == [
        {"entity_id": "light.kitchen_ceiling", "hide": True, "main_entity": True},
        {"entity_id": "light.kitchen_lamp", "hide": False, "main_entity": True},
        {"entity_id": "light.kitchen_spot", "hide": False, "main_entity": True},
    ]
    assert hass.states.get("light.kitchen_ceiling_2") is not None
    assert hass.states.get("light.kitchen_lamp_2") is not None
    assert hass.states.get("light.kitchen_spot_2") is not None

    # The hide flag applies to the lights added in this step.
    assert registry.async_get("light.kitchen_lamp").hidden_by is None
    assert registry.async_get("light.kitchen_spot").hidden_by is None
    assert registry.async_get("light.kitchen_ceiling").hidden_by is RegistryEntryHider.INTEGRATION


async def test_unchanged_selection_keeps_the_lights(
    hass: HomeAssistant,
) -> None:
    """Submitting the unchanged selection does not change anything."""
    entry = await _create_entry(hass)

    result = await _run_edit_lights(hass, entry)
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"],
        user_input=_lights_input(["light.kitchen_ceiling"]),
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "lights_changed"
    await hass.async_block_till_done()

    assert len(entry.options[CONF_CONTROL_LIGHTS]) == 1
    assert hass.states.get("light.kitchen_ceiling_2") is not None


async def test_a_light_cannot_be_selected_twice(
    hass: HomeAssistant,
) -> None:
    """The same light cannot be selected twice in the list."""
    entry = await _create_entry(hass)

    result = await _run_edit_lights(hass, entry)
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"],
        user_input=_lights_input(["light.kitchen_lamp", "light.kitchen_lamp"]),
    )
    assert result["type"] is FlowResultType.ABORT
    await hass.async_block_till_done()

    # The duplicate is stored only once.
    assert entry.options[CONF_CONTROL_LIGHTS] == [
        {"entity_id": "light.kitchen_lamp", "hide": True, "main_entity": True}
    ]


async def test_remove_light_flow(hass: HomeAssistant) -> None:
    """The remove menu item removes only the selected controlled light."""
    entry = await _create_entry(hass)

    result = await _run_edit_lights(hass, entry)
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"],
        user_input=_lights_input(["light.kitchen_ceiling", "light.kitchen_lamp"]),
    )
    assert result["type"] is FlowResultType.ABORT
    await hass.async_block_till_done()

    registry = er.async_get(hass)
    kitchen_entry = registry.async_get("light.kitchen_ceiling_2")
    lamp_entry = registry.async_get("light.kitchen_lamp_2")
    assert kitchen_entry is not None
    assert lamp_entry is not None
    # The controlled lights have no device, so the virtual lights have none.
    assert kitchen_entry.device_id is None
    assert lamp_entry.device_id is None
    kitchen_unique_id = kitchen_entry.unique_id

    # Both controlled lights are hidden before deletion.
    assert registry.async_get("light.kitchen_ceiling").hidden_by is RegistryEntryHider.INTEGRATION
    assert registry.async_get("light.kitchen_lamp").hidden_by is RegistryEntryHider.INTEGRATION

    result = await _run_edit_lights(hass, entry)
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"],
        user_input=_lights_input(["light.kitchen_ceiling"]),
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "lights_changed"
    await hass.async_block_till_done()

    assert hass.states.get("light.kitchen_lamp_2") is None
    assert registry.async_get("light.kitchen_lamp_2") is None
    # The deleted controlled light becomes visible again; the other stays hidden.
    assert registry.async_get("light.kitchen_lamp").hidden_by is None
    assert registry.async_get("light.kitchen_ceiling").hidden_by is RegistryEntryHider.INTEGRATION
    # The other light is untouched.
    assert hass.states.get("light.kitchen_ceiling_2") is not None
    remaining_entry = registry.async_get("light.kitchen_ceiling_2")
    assert remaining_entry is not None
    assert remaining_entry.entity_id == "light.kitchen_ceiling_2"
    assert remaining_entry.unique_id == kitchen_unique_id
    assert entry.state is config_entries.ConfigEntryState.LOADED
    # The menu items must not have created any subentry.
    assert entry.subentries == {}


async def test_edit_lights_can_add_and_remove_at_once(
    hass: HomeAssistant,
) -> None:
    """Removing and adding a light in one form replaces it."""
    entry = await _create_entry(hass)
    registry = er.async_get(hass)

    result = await _run_edit_lights(hass, entry)
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"],
        user_input={
            **_lights_input([]),
            **_lights_input(["light.kitchen_lamp"]),
        },
    )
    assert result["type"] is FlowResultType.ABORT
    await hass.async_block_till_done()

    assert entry.options[CONF_CONTROL_LIGHTS] == [
        {"entity_id": "light.kitchen_lamp", "hide": True, "main_entity": True}
    ]
    assert hass.states.get("light.kitchen_ceiling_2") is None
    assert hass.states.get("light.kitchen_lamp_2") is not None
    # The removed controlled light is visible again, the new one is hidden.
    assert registry.async_get("light.kitchen_ceiling").hidden_by is None
    assert registry.async_get("light.kitchen_lamp").hidden_by is RegistryEntryHider.INTEGRATION


async def test_remove_light_without_lights_aborts(hass: HomeAssistant) -> None:
    """The remove menu item aborts when there is nothing to remove."""
    entry = await _create_entry(hass)
    registry = er.async_get(hass)

    result = await hass.config_entries.subentries.async_init(
        (entry.entry_id, SUBENTRY_TYPE_EDIT_LIGHTS),
        context={"source": config_entries.SOURCE_USER},
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "user"

    # Removing the only controlled light leaves the entry without any.
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"],
        user_input=_lights_input([]),
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "lights_changed"
    await hass.async_block_till_done()

    assert entry.options[CONF_CONTROL_LIGHTS] == []
    assert hass.states.get("light.kitchen_ceiling_2") is None
    assert registry.async_get("light.kitchen_ceiling").hidden_by is None

    # With no controlled lights left there is nothing to remove.
    result = await hass.config_entries.subentries.async_init(
        (entry.entry_id, SUBENTRY_TYPE_EDIT_LIGHTS),
        context={"source": config_entries.SOURCE_USER},
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "user"


async def test_an_empty_selection_removes_every_light(
    hass: HomeAssistant,
) -> None:
    """Deselecting every light removes them all."""
    entry = await _create_entry(hass)

    result = await _run_edit_lights(hass, entry)
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"],
        user_input=_lights_input([]),
    )
    assert result["type"] is FlowResultType.ABORT
    await hass.async_block_till_done()

    assert entry.options[CONF_CONTROL_LIGHTS] == []
    assert hass.states.get("light.kitchen_ceiling_2") is None
    assert er.async_get(hass).async_get("light.kitchen_ceiling").hidden_by is None


async def test_supported_subentry_types_are_menu_items(
    hass: HomeAssistant,
) -> None:
    """The add and remove menu items are registered as subentry types."""
    entry = await _create_entry(hass)

    assert entry.supported_subentry_types == {
        SUBENTRY_TYPE_EDIT_LIGHTS: {"supports_reconfigure": False},
    }


async def test_options_flow_has_no_manage_step(hass: HomeAssistant) -> None:
    """The options flow only edits the switches, timer and suffix."""
    entry = await _create_entry(hass)

    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "init"
    assert "manage_lights" not in result["data_schema"].schema
