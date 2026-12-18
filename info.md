# Switch Controlled Light

A virtual light entity that mirrors a chosen light's state, brightness, color
and effects — but is only considered *on* when every selected switch is on.

## Configuration

- **Name** — friendly name used for the switch group.
- **Required switches** — one or more switches; every one must be on for the
  virtual lights to report `on`.
- **Controlled lights** — one or more underlying light entities whose state is
  mirrored. Each becomes its own virtual light.
- **Hide the controlled lights in the UI** — hides the controlled lights chosen
  in that step so only the virtual lights are visible. Enabled by default.
- **Make the virtual light the main entity of the device** — a main entity of a
  device is shown with the name of the device instead of a name of its own.
  Enabled by default.
- **Virtual light name suffix (optional)** — appended to the controlled light's
  name to tell the virtual light apart from it.
- **Auto-close timer (optional)** — a `timer.*` entity that is restarted on
  every on/off action; when it finishes, the required switches are turned off,
  unless a controlled light is still on.
- **Pre-power trigger binary sensor (optional)** — a `binary_sensor`; when it
  changes from `off` to `on`, the required switches are turned on ahead of
  time so the light is powered and online before it is turned on manually.
- **Wait for the switches to report `on` (optional)** — a switch that powers a
  light needs a moment to actually energize it, and the light behind it can be
  unavailable during that window. When this is enabled, the light is only turned
  on after every required switch reports `on`. Enabled by default.
- **Power timeout (optional)** — how long the light waits for the switches to
  report `on` before it is turned on anyway, and how long it keeps retrying a
  turn on that fails or does not take effect. Defaults to 10 seconds.

The integration's menu has an entry to change the controlled lights without
deleting the switch group:

- **Edit controlled lights** — one form with an entity picker that holds the
  lights the switch group controls. The lights that are controlled already are
  selected, so removing one from the selection removes it from the switch group
  and adding one adds it. Removing a controlled light deletes its virtual light
  and makes the controlled light visible again. The changes are applied when
  you save the form.

The virtual light attaches to the device of the controlled light, so both show
up together in the device page.

See the [repository README](https://github.com/xmcx3/switch_controlled_light)
for installation instructions and details.