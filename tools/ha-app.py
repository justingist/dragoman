#!/usr/bin/env python3
"""Puts the Home Assistant app together (homeassistant/, docs/homeassistant.md).

    python tools/ha-app.py [folder]      default: dist/dragoman_procurve

Home Assistant builds an app from its own folder alone, so the agent has to be in there. This copies it in instead of keeping a second
copy in the repository. The result is the folder to put into Home Assistant's `local_apps`.
"""
import os
import shutil
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BINARY = (".png",)


def sources():
    """{path in the app: file in the repository}"""
    out = {name: os.path.join(ROOT, name) for name in ("LICENSE", "NOTICE")}
    app, agent = os.path.join(ROOT, "homeassistant"), os.path.join(ROOT, "agent")
    for folder, dirs, files in os.walk(app):
        dirs[:] = [d for d in dirs if d != "__pycache__"]
        for name in files:
            path = os.path.join(folder, name)
            out[os.path.relpath(path, app).replace(os.sep, "/")] = path
    for name in os.listdir(agent):
        if name.endswith(".py") or name == "requirements.txt":
            out["agent/" + name] = os.path.join(agent, name)
    return out


def build(target):
    if os.path.exists(target) and os.listdir(target):
        raise SystemExit(f"{target} is not empty: remove it first")
    for name, path in sorted(sources().items()):
        to = os.path.join(target, name)
        os.makedirs(os.path.dirname(to), exist_ok=True)
        if name.endswith(BINARY):
            shutil.copyfile(path, to)
            continue
        with open(path, "rb") as fh:
            text = fh.read().replace(b"\r\n", b"\n")     # a Windows checkout may have CRLF, which Linux does not run
        with open(to, "wb") as fh:
            fh.write(text)


if __name__ == "__main__":
    folder = sys.argv[1] if len(sys.argv) > 1 else os.path.join(ROOT, "dist", "dragoman_procurve")
    build(folder)
    print(folder)
