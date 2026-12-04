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
- **Virtual light name suffix (optional)** — appended to the controlled light's
  name to tell the virtual light apart from it.
- **Auto-close timer (optional)** — a `timer.*` entity that is restarted on
  every on/off action; when it finishes, the required switches are turned off.

The integration's menu has two entries to change the controlled lights without
deleting the switch group:

- **Add light** — adds one or more lights to the switch group. Each of them
  becomes its own virtual light.
- **Remove light** — removes controlled lights from the switch group. Removing
  one deletes its virtual light and makes the controlled light visible again.

The virtual light attaches to the device of the controlled light, so both show
up together in the device page.

See the [repository README](https://github.com/xmcx3/switch_controlled_light)
for installation instructions and details.