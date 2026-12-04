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
  every on/off action; when it finishes, the required switches are turned off.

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