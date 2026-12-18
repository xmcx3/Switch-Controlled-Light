# Switch Controlled Light

A virtual light entity that mirrors a chosen light's state, brightness, color
and effects — but is only considered *on* when every selected switch is on.

## Use cases

- Only light a room when the door contact is closed and the motion sensor's
  relay is on.
- Force a smart bulb to follow a wall switch's state without losing color and
  brightness control.
- Combine with an `input_boolean` or `input_number` (via a `template switch`)
  to drive complex conditions without writing YAML.

## Features

- Mirrors all light attributes from the controlled entity (HS/RGB/RGBW/RGBWW
  color, color temperature, brightness, effects, transitions).
- Reports `available` only when every tracked entity is available.
- Optionally waits for the switches to report `on` before the light is turned
  on, so a switch that powers the light has time to energize it, and retries a
  turn on that fails or does not take effect.
- Optional pre-power trigger: when a chosen `binary_sensor` changes from `off`
  to `on`, the switches are turned on ahead of time so the light is already
  powered and online before it is turned on manually.
- Optional auto-close timer that switches the controlled switches off when the
  timer finishes, unless a controlled light is still on.
- One switch group can drive any number of lights.
- The virtual light lives on the same device as the light it mirrors, so both
  show up together in the device page.
- The controlled light can be hidden in the UI, so only the virtual light is
  visible. Hiding only affects the UI: the controlled light keeps working and
  can still be called from automations.
- Bronze-tier Home Assistant quality scale: config flow, options flow,
  tests, translations.

## Installation

### HACS (recommended)

1. Make sure [HACS](https://hacs.xyz/) is installed.
2. Add this repository as a **Custom repository** in HACS (category
   *Integration*).
3. Install *Switch Controlled Light* from HACS.
4. Restart Home Assistant.

### Manual

1. Copy `custom_components/switch_controlled_light/` into your Home Assistant
   `config/custom_components/` directory.
2. Restart Home Assistant.

## Configuration

*Settings → Devices & Services → Add integration → Switch Controlled Light*

You will be asked for:

- **Name** — the friendly name of the switch group.
- **Required switches** — one or more switches; every one must be on for the
  virtual lights to report `on`.
- **Auto-close timer (optional)** — a `timer.*` entity that is restarted on
  every on/off action; when it finishes, the required switches are turned off,
  unless a controlled light is still on.
- **Pre-power trigger binary sensor (optional)** — a `binary_sensor`; when it
  changes from `off` to `on`, the required switches are turned on ahead of
  time (and the auto-close timer is restarted). If all switches are already
  `on`, nothing is done. A state coming from `unavailable` or restored at
  startup does not trigger it. Combine several sensors or conditions into a
  template binary sensor and select that instead.
- **Wait for the switches to report `on` (optional)** — a switch that powers a
  light needs a moment to actually energize it, and the light behind it can be
  unavailable during that window. When this is enabled, the light is only turned
  on after every required switch reports `on`. Enabled by default.
- **Power timeout (optional)** — how long the light waits for the switches to
  report `on` before it is turned on anyway, and how long it keeps retrying a
  turn on that fails or does not take effect. A switch that never reports `on`
  (a broken entity, a device that is offline) must not block the light
  forever. Defaults to 10 seconds.
- **Virtual light name suffix (optional)** — appended to the controlled light's
  name to tell the virtual light apart from it. Defaults to `（受控）`.

In the second step you choose the controlled lights:

- **Controlled lights** — one or more light entities whose state is mirrored.
  Each of them becomes its own virtual light entity.
- **Hide the controlled lights in the UI** — hides the selected controlled
  lights so only the virtual lights are visible. This one checkbox applies to
  all lights selected in the step. Enabled by default.
- **Make the virtual light the main entity of the device** — a main entity of a
  device is shown with the name of the device instead of a name of its own. It
  only applies to a controlled light that has a device. Enabled by default.

The switch group is configured once and can drive any number of lights. All
lights of a switch group share the group's switches and timer, and each one is
its own virtual light entity that can be turned on or off independently.

Each virtual light is named after the light it mirrors, followed by the
configured suffix, for example `Kitchen Ceiling（受控）`. The virtual light
attaches to the device of the controlled light, so it appears next to it in the
device page. When the controlled light has no device (a YAML or template
light), the virtual light stays without a device.

By default the virtual light is the *main entity* of that device, so it is
shown with the name of the device (`Hue Bulb`) instead of a name of its own.
Turn off *Make the virtual light the main entity of the device* to get the
name with the suffix back.

To change the controlled lights without deleting the switch group, use the
integration's menu:

- **修改受控灯 / Edit controlled lights** — one form with an entity picker that
  holds the lights the switch group controls. The lights that are controlled
  already are selected, so removing one from the selection removes it from the
  switch group and adding one adds it. Removing a controlled light deletes its
  virtual light and makes the controlled light visible again. The changes are
  applied when you save the form.

Removing the whole integration entry deletes the switch group and all of its
lights, and also makes all controlled lights visible again.

## Limitations

- The integration only reports `on` when *all* required switches are on. It
  does not turn them off automatically except through the optional timer.
- The virtual light is read-only regarding the controlled light's underlying
  state — if you turn the controlled light on manually while a required
  switch is off, the virtual light will still report `off`.

## Development

```bash
# Lint and format
uv run ruff check
uv run ruff format

# Run tests
uv run pytest
```
