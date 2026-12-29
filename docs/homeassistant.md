# As a Home Assistant app

`homeassistant/` runs the agent as an app (formerly add-on) of Home Assistant OS, for **one HP ProCurve 2824 or 2848**
(`docs/procurve.md`). For any other switch, or without Home Assistant OS, run the container (`docs/deploy.md`).

Not affiliated with or endorsed by the Open Home Foundation or Nabu Casa.

## Install

1. Put the app's folder together. Home Assistant builds an app from its own folder alone, so this copies the agent into it:

       python tools/ha-app.py

2. Copy `dist/dragoman_procurve` into Home Assistant's `local_apps` share, with its Samba app.
3. In Settings, Apps, App store, choose "Check for updates" and install **Dragoman for ProCurve** under "Local apps".
4. Follow the app's Documentation tab ([`homeassistant/DOCS.md`](../homeassistant/DOCS.md)).

Adding this repository's address to the app store does not work: the repository holds no built image and no second copy of the agent.

## How it works

`run.py` turns the app's options into the agent's settings, prepares `/data/state`, gives up root and becomes the agent. The device's MAC is made at
the first start and kept in `/data`. Nothing is published: the controller adopts over the inform (`docs/seed.md`). A setting without an
option of its own goes into "Extra settings", except the ones that would get past "Allow changes".

## Proven, and not

Built and run on one Home Assistant OS machine (2026-12-29), with a real 2824 and a UniFi OS console: `docs/procurve.md` says what worked. Not tried:
updating the app, and restoring it from a backup.
