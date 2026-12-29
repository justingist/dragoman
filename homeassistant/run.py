"""Starts dragoman as a Home Assistant app: turns the app's options into the agent's settings, then becomes the agent.

Home Assistant writes the options to /data/options.json and keeps /data across restarts and updates. This runs as root only
as long as it takes to prepare /data/state; the agent itself runs as user 1000.
"""
import json
import os
import re
import secrets
import sys

DATA, APP, USER = "/data", "/app", 1000
KEEP = ("PATH", "LANG", "LC_ALL", "TZ", "PYTHONUNBUFFERED", "PYTHONDONTWRITEBYTECODE")    # not Home Assistant's own token
NEEDED = {"controller_address": "Controller address", "switch_address": "Switch address",
          "read_community": "Read community", "uplink_port": "Uplink port"}

# Settings with an option of their own, or that the app depends on: not for Extra settings
OWN = ("DEVICE_BACKEND", "DEVICE_MAC", "DEVICE_HOSTNAME", "STATE_DIR", "SNMP_HOST", "SNMP_COMMUNITY", "SNMP_UPLINK",
       "PROCURVE_MAX_PORTS", "PROCURVE_PROTECT", "PROCURVE_MGMT_VLAN")


class OptionError(ValueError):
    """An option the app cannot start with, in the words of its Configuration tab."""


def own_mac(data):
    """The device's identity in UniFi. Made once: with another one the controller would see a new switch."""
    path = os.path.join(data, "device_mac")
    try:
        with open(path, encoding="ascii") as fh:
            found = fh.read().strip()
        if re.fullmatch(r"([0-9a-f]{2}:){5}[0-9a-f]{2}", found):
            return found
    except FileNotFoundError:
        pass
    made = "74:83:c2:" + ":".join(f"{b:02x}" for b in secrets.token_bytes(3))
    with open(path + ".tmp", "w", encoding="ascii") as fh:
        fh.write(made + "\n")
    os.replace(path + ".tmp", path)
    return made


def host(options, name):
    text = str(options[name]).strip()
    if not re.fullmatch(r"[A-Za-z0-9]([A-Za-z0-9.-]*[A-Za-z0-9])?", text):
        raise OptionError(f"{NEEDED[name]}: give only an address, such as 192.168.1.10, without http:// or a port")
    return text


def settings(options, data):
    """The agent's settings for these options."""
    for name, words in NEEDED.items():
        if options.get(name) in (None, ""):
            raise OptionError(f"{words}: required")
    changes = options.get("allow_changes") is True
    if changes and not options.get("write_community"):
        raise OptionError("Write community: required when Allow changes is on")
    env = {
        "DEVICE_BACKEND": "snmp", "DEVICE_MODEL": "US24PRO2", "DEVICE_MODEL_DISPLAY": "USW-Pro-24", "DEVICE_SYSID": "60215",
        "DEVICE_MAC": (options.get("device_mac") or own_mac(data)).lower(),
        "DEVICE_HOSTNAME": options.get("switch_name") or "ProCurve-2824",
        "DEVICE_SSH_PORT": "2222",      # not published: the controller adopts over the agent's own connection
        "STATE_DIR": os.path.join(data, "state"),
        "INFORM_URL": f"http://{host(options, 'controller_address')}:8080/inform",
        "SNMP_HOST": host(options, "switch_address"), "SNMP_COMMUNITY": str(options["read_community"]),
        "SNMP_UPLINK": str(options["uplink_port"]),
        "PROCURVE_CONTROL": "1", "PROCURVE_APPLY": "1" if changes else "0",
        "PROCURVE_MAX_PORTS": str(options.get("max_changed_ports") or 8),
    }
    if changes:
        env["PROCURVE_WRITE_COMMUNITY"] = str(options["write_community"])
    for option, name in (("protected_ports", "PROCURVE_PROTECT"), ("management_vlan", "PROCURVE_MGMT_VLAN")):
        if options.get(option):
            env[name] = str(options[option])
    for line in options.get("extra_settings") or ():
        name, _, value = line.partition("=")
        # An _APPLY here would get past Allow changes.
        if name in OWN or name.endswith(("_APPLY", "_CONTROL", "_WRITE_COMMUNITY")):
            raise OptionError(f"Extra settings: {name} cannot be set there; use the app's own option")
        env[name] = value
    return env


def prepare(data):
    """Makes the state folder, and gives up root for good."""
    state = os.path.join(data, "state")
    os.makedirs(state, mode=0o700, exist_ok=True)
    if os.getuid() != 0:
        return
    os.chmod(data, os.stat(data).st_mode | 0o011)       # user 1000 must get through to its folder, not read this one
    for folder, _, files in os.walk(state):
        for path in (folder, *(os.path.join(folder, f) for f in files)):
            os.chown(path, USER, USER, follow_symlinks=False)
    os.setgroups([])
    os.setgid(USER)
    os.setuid(USER)


def main(data=DATA, app=APP):
    try:
        with open(os.path.join(data, "options.json"), encoding="utf-8") as fh:
            env = settings(json.load(fh), data)
    except OptionError as exc:
        print(f"This app cannot start. In its Configuration tab, {exc}", file=sys.stderr)
        return 78
    print("Allow changes is " + ("ON: what you set in UniFi is sent to the switch" if env["PROCURVE_APPLY"] == "1" else
                                 "off: the switch is only shown, and the log says what would change"), flush=True)
    prepare(data)
    os.chdir(app)
    env = {k: os.environ[k] for k in KEEP if k in os.environ} | {"HOME": "/nonexistent"} | env     # its user's, not root's
    os.execve(sys.executable, [sys.executable, os.path.join(app, "dragoman.py")], env)


if __name__ == "__main__":
    sys.exit(main())
