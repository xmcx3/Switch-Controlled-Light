"""Config flow for Switch Controlled Light."""

from __future__ import annotations

from typing import Any

import probatio
from homeassistant.components import light as light_domain
from homeassistant.components import switch as switch_domain
from homeassistant.components import timer as timer_domain
from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    ConfigSubentryFlow,
    OptionsFlow,
    SubentryFlowResult,
)
from homeassistant.const import ATTR_FRIENDLY_NAME, CONF_NAME
from homeassistant.core import callback
from homeassistant.helpers import selector

from .const import (
    CONF_ADD_LIGHTS,
    CONF_CLOSE_TIMER,
    CONF_CONTROL_LIGHTS,
    CONF_HIDE_CONTROL_LIGHT,
    CONF_NAME_SUFFIX,
    CONF_REMOVE_LIGHTS,
    CONF_SWITCHES,
    CONFIG_ENTRY_MINOR_VERSION,
    CONFIG_ENTRY_VERSION,
    DEFAULT_NAME_SUFFIX,
    DOMAIN,
    SUBENTRY_TYPE_ADD_LIGHT,
    SUBENTRY_TYPE_REMOVE_LIGHT,
)
from .helper import (
    ControlledLight,
    async_remove_virtual_entities,
    async_unhide_control_lights,
    controlled_lights_of,
    controlled_lights_to_options,
)

USER_SCHEMA = probatio.Schema(
    {
        probatio.Required(CONF_NAME): selector.TextSelector(),
        probatio.Required(CONF_SWITCHES): selector.EntitySelector(
            selector.EntitySelectorConfig(
                domain=switch_domain.DOMAIN,
                multiple=True,
            )
        ),
        probatio.Optional(CONF_CLOSE_TIMER): selector.EntitySelector(
            selector.EntitySelectorConfig(domain=timer_domain.DOMAIN)
        ),
        probatio.Optional(CONF_NAME_SUFFIX, default=DEFAULT_NAME_SUFFIX): selector.TextSelector(),
    }
)

LIGHT_SCHEMA = probatio.Schema(
    {
        probatio.Required(CONF_CONTROL_LIGHTS): selector.EntitySelector(
            selector.EntitySelectorConfig(domain=light_domain.DOMAIN, multiple=True)
        ),
        probatio.Optional(CONF_HIDE_CONTROL_LIGHT, default=True): selector.BooleanSelector(),
    }
)

# The options form omits the name (which is the entry title and only set during
# creation); switches, timer and suffix can be changed.
OPTIONS_SCHEMA = probatio.Schema(
    {
        probatio.Required(CONF_SWITCHES): selector.EntitySelector(
            selector.EntitySelectorConfig(
                domain=switch_domain.DOMAIN,
                multiple=True,
            )
        ),
        probatio.Optional(CONF_CLOSE_TIMER): selector.EntitySelector(
            selector.EntitySelectorConfig(domain=timer_domain.DOMAIN)
        ),
        probatio.Optional(CONF_NAME_SUFFIX, default=DEFAULT_NAME_SUFFIX): selector.TextSelector(),
    }
)

# The "add light" menu item of the config entry.
ADD_LIGHT_SCHEMA = probatio.Schema(
    {
        probatio.Required(CONF_ADD_LIGHTS): selector.EntitySelector(
            selector.EntitySelectorConfig(domain=light_domain.DOMAIN, multiple=True)
        ),
        probatio.Optional(CONF_HIDE_CONTROL_LIGHT, default=True): selector.BooleanSelector(),
    }
)


def _control_lights_of(user_input: dict[str, Any]) -> list[str]:
    """Return the controlled light entity ids submitted by the user."""
    raw = user_input.get(CONF_CONTROL_LIGHTS)
    if isinstance(raw, str):
        return [raw] if raw else []
    if isinstance(raw, list):
        return [light for light in raw if isinstance(light, str) and light]
    return []


def _control_light_entries(user_input: dict[str, Any]) -> list[dict[str, Any]]:
    """Serialize the submitted light selection, applying the shared hide flag."""
    hide = bool(user_input.get(CONF_HIDE_CONTROL_LIGHT, True))
    return [{"entity_id": entity_id, "hide": hide} for entity_id in _control_lights_of(user_input)]


def _normalized_suffix(value: Any) -> str:
    """Return the configured suffix, falling back to the default."""
    if isinstance(value, str) and value.strip():
        return value
    return DEFAULT_NAME_SUFFIX


class SwitchControlledLightConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle a config flow for Switch Controlled Light."""

    VERSION = CONFIG_ENTRY_VERSION
    MINOR_VERSION = CONFIG_ENTRY_MINOR_VERSION

    def __init__(self) -> None:
        """Initialize the config flow."""
        self._entry_options: dict[str, Any] = {}

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        """Return the options flow."""
        return SwitchControlledLightOptionsFlow()

    @classmethod
    def async_get_supported_subentry_types(
        cls, config_entry: ConfigEntry
    ) -> dict[str, type[ConfigSubentryFlow]]:
        """Return the subentry types used as menu items of the config entry.

        Home Assistant builds the "more options" menu of a config entry from
        the supported subentry types: every type becomes its own menu item
        whose label the integration controls. It is the only way an
        integration can add menu items next to the built-in ones.

        The flows behind these types never store anything in a subentry. They
        only update the options of the config entry and end the flow.
        """
        return {
            SUBENTRY_TYPE_ADD_LIGHT: AddLightFlow,
            SUBENTRY_TYPE_REMOVE_LIGHT: RemoveLightFlow,
        }

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Ask for the switch group."""
        if user_input is not None:
            options = dict(user_input)
            options[CONF_NAME_SUFFIX] = _normalized_suffix(options.get(CONF_NAME_SUFFIX))
            timer = options.get(CONF_CLOSE_TIMER)
            if not isinstance(timer, str) or not timer:
                options.pop(CONF_CLOSE_TIMER, None)

            match = {
                CONF_NAME: options[CONF_NAME],
                CONF_SWITCHES: options[CONF_SWITCHES],
            }
            if timer := options.get(CONF_CLOSE_TIMER):
                match[CONF_CLOSE_TIMER] = timer
            self._async_abort_entries_match(match)

            self._entry_options = options
            return await self.async_step_light()

        return self.async_show_form(step_id="user", data_schema=USER_SCHEMA)

    async def async_step_light(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Ask which lights the switch group controls."""
        if user_input is not None:
            control_lights = _control_light_entries(user_input)
            if not control_lights:
                return self.async_show_form(
                    step_id="light",
                    data_schema=LIGHT_SCHEMA,
                    errors={"base": "no_control_light"},
                )

            options = {**self._entry_options, CONF_CONTROL_LIGHTS: control_lights}
            return self.async_create_entry(
                title=self._entry_options[CONF_NAME],
                data={},
                options=options,
            )

        return self.async_show_form(
            step_id="light",
            data_schema=LIGHT_SCHEMA,
            description_placeholders={"name": self._entry_options.get(CONF_NAME, "")},
        )


class SwitchControlledLightOptionsFlow(OptionsFlow):
    """Update the switch group of a config entry."""

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Update the switches, timer and name suffix."""
        if user_input is not None:
            options = dict(self.config_entry.options)
            options[CONF_SWITCHES] = list(user_input.get(CONF_SWITCHES, []))
            options[CONF_NAME_SUFFIX] = _normalized_suffix(user_input.get(CONF_NAME_SUFFIX))

            timer = user_input.get(CONF_CLOSE_TIMER)
            if isinstance(timer, str) and timer:
                options[CONF_CLOSE_TIMER] = timer
            else:
                options.pop(CONF_CLOSE_TIMER, None)

            return self.async_create_entry(title="", data=options)

        return self.async_show_form(
            step_id="init",
            data_schema=self.add_suggested_values_to_schema(
                OPTIONS_SCHEMA, self.config_entry.options
            ),
        )


class _ControlledLightFlow(ConfigSubentryFlow):
    """Base class of the flows behind the add/remove light menu items.

    The flows do not create a subentry. They update the options of the config
    entry and end with an abort, so the config entry keeps storing its
    controlled lights in its options.
    """

    def _entry(self) -> ConfigEntry:
        """Return the config entry the flow belongs to."""
        return self.hass.config_entries.async_get_known_entry(self.handler[0])

    def _current_lights(self) -> list[ControlledLight]:
        """Return the controlled lights of the config entry."""
        return controlled_lights_of(self._entry())

    def _light_label(self, entity_id: str) -> str:
        """Return a human readable label for a controlled light."""
        state = self.hass.states.get(entity_id)
        if state is not None and (friendly_name := state.attributes.get(ATTR_FRIENDLY_NAME)):
            return str(friendly_name)
        return entity_id


class AddLightFlow(_ControlledLightFlow):
    """Add controlled lights to a config entry."""

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        """Ask which lights to add."""
        if user_input is not None:
            add_ids = _selected_entities(user_input.get(CONF_ADD_LIGHTS))
            current = self._current_lights()
            existing = {light.entity_id for light in current}

            duplicates = [entity_id for entity_id in add_ids if entity_id in existing]
            if duplicates:
                return self.async_show_form(
                    step_id="user",
                    data_schema=ADD_LIGHT_SCHEMA,
                    errors={"base": "already_configured"},
                )

            if not add_ids:
                return self.async_show_form(
                    step_id="user",
                    data_schema=ADD_LIGHT_SCHEMA,
                    errors={"base": "no_control_light"},
                )

            hide = bool(user_input.get(CONF_HIDE_CONTROL_LIGHT, True))
            lights = [*current]
            lights.extend(ControlledLight(entity_id, hide) for entity_id in add_ids)

            options = dict(self._entry().options)
            options[CONF_CONTROL_LIGHTS] = controlled_lights_to_options(lights)
            self.hass.config_entries.async_update_entry(self._entry(), options=options)

            # The options update triggers the update listener of the entry,
            # which reloads it and creates the virtual lights of the added
            # lights.
            return self.async_abort(reason="lights_added")

        return self.async_show_form(step_id="user", data_schema=ADD_LIGHT_SCHEMA)


class RemoveLightFlow(_ControlledLightFlow):
    """Remove controlled lights from a config entry."""

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        """Ask which lights to remove."""
        current = self._current_lights()

        if user_input is not None:
            remove_ids = _selected_entities(user_input.get(CONF_REMOVE_LIGHTS))
            existing = {light.entity_id: light for light in current}

            removed: list[ControlledLight] = []
            for entity_id in remove_ids:
                light = existing.pop(entity_id, None)
                if light is None:
                    continue
                removed.append(light)
                async_unhide_control_lights(self.hass, entity_id)

            if not removed:
                # Nothing was selected, so there is nothing to update either.
                return self.async_abort(reason="lights_removed")

            options = dict(self._entry().options)
            options[CONF_CONTROL_LIGHTS] = controlled_lights_to_options(existing.values())
            self.hass.config_entries.async_update_entry(self._entry(), options=options)

            # The virtual entities of the removed lights have to go away. The
            # options update that ends the flow reloads the integration, which
            # creates the entities of the remaining lights.
            async_remove_virtual_entities(self.hass, self._entry(), removed)
            return self.async_abort(reason="lights_removed")

        if not current:
            return self.async_abort(reason="no_lights")

        return self.async_show_form(
            step_id="user",
            data_schema=self._remove_lights_schema(current),
        )

    def _remove_lights_schema(self, current: list[ControlledLight]) -> probatio.Schema:
        """Build the remove-lights form for the current controlled lights."""
        return probatio.Schema(
            {
                probatio.Optional(CONF_REMOVE_LIGHTS): selector.SelectSelector(
                    selector.SelectSelectorConfig(
                        options=[
                            selector.SelectOptionDict(
                                value=light.entity_id,
                                label=self._light_label(light.entity_id),
                            )
                            for light in current
                        ],
                        multiple=True,
                        mode=selector.SelectSelectorMode.LIST,
                    )
                )
            }
        )


def _selected_entities(value: Any) -> list[str]:
    """Return entity ids from a select or entity selector value."""
    if isinstance(value, str):
        return [value] if value else []
    if isinstance(value, list):
        return [entity_id for entity_id in value if isinstance(entity_id, str) and entity_id]
    return []
