"""Constants for the Switch Controlled Light integration."""

from __future__ import annotations

from homeassistant.const import Platform

DOMAIN = "switch_controlled_light"
PLATFORMS: list[Platform] = [Platform.LIGHT]

CONFIG_ENTRY_VERSION = 3
CONFIG_ENTRY_MINOR_VERSION = 1

CONF_CLOSE_TIMER = "timer"
CONF_CONTROL_LIGHTS = "control_lights"
CONF_SWITCHES = "switches"

# Whether the controlled light itself is hidden in the UI. The virtual light
# mirrors the controlled light, so showing both is confusing. Hiding only
# affects the UI: the controlled light keeps working and can still be called.
CONF_HIDE_CONTROL_LIGHT = "hide_control_light"

# Whether the virtual light is the main entity of the device of the controlled
# light. The main entity of a device is shown with the name of the device
# instead of a name of its own.
CONF_MAIN_ENTITY = "main_entity"

# Entity option holding the name this integration wrote to the entity registry.
# It tells an own name apart from a name the user set in the registry.
OPTION_WRITTEN_NAME = "written_name"

# Suffix appended to the controlled light's friendly name to tell the virtual
# light apart from it. Configurable per config entry.
CONF_NAME_SUFFIX = "name_suffix"

# Subentry type used for the "edit controlled lights" menu item of the config
# entry. The subentry flow never stores anything in a subentry: it only exists
# because Home Assistant builds the entry's menu from the supported subentry
# types, and that is the only way an integration can add its own menu items
# next to the built-in ones.
SUBENTRY_TYPE_EDIT_LIGHTS = "edit_lights"

# Default suffix used when none is configured or the configured one is blank.
# The fullwidth brackets are intentional: the suffix is shown next to the
# controlled light's name, where they read better than ASCII brackets.
DEFAULT_NAME_SUFFIX = "（受控）"  # noqa: RUF001

# Subentry type used by version 1 and 2 entries. Version 3 entries no longer
# use subentries for their controlled lights, but the migration still reads and
# removes them. This is unrelated to the add/remove light menu items above,
# which never store anything in a subentry.
SUBENTRY_TYPE_LIGHT = "light"

# Event fired by the timer integration when a timer finishes. The constant
# lives in ``homeassistant.components.timer`` on older releases and moved to
# ``homeassistant.components.timer.const`` later without being re-exported, so
# the event name is spelled out here to stay compatible with both.
EVENT_TIMER_FINISHED = "timer.finished"

# Whether the virtual light waits for the switches to report "on" before it
# turns the controlled light on.
#
# A switch entity reports "on" as soon as the command reached the device, but
# a relay or a switch that powers a light needs a moment to actually energize.
# The light behind it can be unavailable during that window, so turning it on
# too early silently does nothing. Waiting for the switches to report "on"
# removes that race.
CONF_WAIT_FOR_POWER = "wait_for_power"

# How long the virtual light waits for the switches to report "on" before it
# turns the controlled light on anyway, and how long it keeps retrying a turn
# on that fails or does not take effect. A switch that never reports "on" (a
# broken entity, a device that is offline) must not block the light forever.
CONF_POWER_TIMEOUT = "power_timeout"

# Default value of CONF_POWER_TIMEOUT in seconds.
DEFAULT_POWER_TIMEOUT = 10

# Optional binary_sensor that pre-energizes the switches before the light is
# turned on. When it goes from "off" to "on", the group's switches are turned
# on so the controlled light is already powered and online when the light is
# turned on later.
CONF_PRE_POWER_SENSOR = "pre_power_sensor"

# How long the virtual light waits before it sends the turn on command again
# after the call failed or did not take effect.
RETRY_DELAY = 2
