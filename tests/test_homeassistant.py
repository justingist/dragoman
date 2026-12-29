"""The Home Assistant app (docs/homeassistant.md): its launcher, homeassistant/run.py, and the folder tools/ha-app.py puts together."""

import contextlib
import importlib.util
import io
import json
import os
import re
import tempfile
import unittest
from unittest import mock

import tests.util
import settings


def load(name, *path):
    spec = importlib.util.spec_from_file_location(name, os.path.join(tests.util.ROOT, *path))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


run = load("ha_run", "homeassistant", "run.py")
ha_app = load("ha_app", "tools", "ha-app.py")

GOOD = {"controller_address": "192.0.2.1", "switch_address": "192.0.2.9", "read_community": "ro", "uplink_port": 24,
        "switch_name": "ProCurve-2824", "allow_changes": False, "max_changed_ports": 8, "extra_settings": []}


def read(*path):
    with open(os.path.join(tests.util.ROOT, *path), encoding="utf-8") as fh:
        return fh.read()


class Launcher(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.data = folder.name

    def env(self, **more):
        return run.settings({**GOOD, **more}, self.data)

    def test_the_agent_accepts_what_comes_out(self):
        for more in ({}, {"device_mac": "74:83:C2:01:02:03"}, {"extra_settings": ["DEVICE_VERSION=7.6.11.17272"]},
                     {"allow_changes": True, "write_community": "rw", "protected_ports": "1-4", "management_vlan": "20"},
                     {"extra_settings": ["CONTROLLER_URL=https://192.0.2.1", "CONTROLLER_API_KEY=k", "CONTROLLER_PIN=" + "ab" * 32]}):
            with self.subTest(more):
                self.assertEqual(settings.validate(self.env(**more)), ([], []))

    def test_only_allow_changes_turns_changes_on(self):
        self.assertEqual(self.env()["PROCURVE_APPLY"], "0")
        self.assertEqual(self.env(allow_changes="true")["PROCURVE_APPLY"], "0")
        off = self.env(write_community="rw")
        self.assertEqual(off["PROCURVE_APPLY"], "0")
        self.assertNotIn("PROCURVE_WRITE_COMMUNITY", off)
        self.assertEqual(self.env(allow_changes=True, write_community="rw")["PROCURVE_APPLY"], "1")
        with self.assertRaisesRegex(run.OptionError, "Write community"):
            self.env(allow_changes=True)
        for line in ("PROCURVE_APPLY=1", "GS348T_CONTROL=1", "PROCURVE_WRITE_COMMUNITY=x", "STATE_DIR=/x", "PROCURVE_PROTECT="):
            with self.subTest(line), self.assertRaisesRegex(run.OptionError, "cannot be set there"):
                self.env(extra_settings=[line])

    def test_missing_and_odd_addresses(self):
        for name in run.NEEDED:
            with self.subTest(name), self.assertRaisesRegex(run.OptionError, "required"):
                self.env(**{name: None})
        for bad in ("http://192.0.2.1", "192.0.2.1:8443", "a b", "x/y"):
            with self.subTest(bad), self.assertRaisesRegex(run.OptionError, "only an address"):
                self.env(controller_address=bad)

    def test_the_mac_stays(self):
        first = self.env()["DEVICE_MAC"]
        self.assertRegex(first, r"^74:83:c2(:[0-9a-f]{2}){3}$")
        self.assertEqual(self.env()["DEVICE_MAC"], first)

    def start(self, options):
        with open(os.path.join(self.data, "options.json"), "w", encoding="utf-8") as fh:
            json.dump(options, fh)
        calls, said = mock.Mock(), io.StringIO()
        with mock.patch.multiple(os, create=True, getuid=lambda: 0, chown=calls.chown, setgroups=calls.setgroups, setgid=calls.setgid,
                                 setuid=calls.setuid, execve=calls.execve, chdir=calls.chdir, chmod=calls.chmod), \
                mock.patch.dict(os.environ, {"SUPERVISOR_TOKEN": "t"}), \
                contextlib.redirect_stdout(said), contextlib.redirect_stderr(said):
            return run.main(self.data, "/app"), calls, said.getvalue()

    def test_root_is_given_up_before_the_agent_and_the_token_stays_behind(self):
        _, calls, said = self.start(GOOD)
        self.assertEqual([c[0] for c in calls.mock_calls][-5:], ["setgroups", "setgid", "setuid", "chdir", "execve"])
        self.assertEqual((calls.setgid.call_args.args, calls.setuid.call_args.args), ((1000,), (1000,)))
        env = calls.execve.call_args.args[2]
        self.assertNotIn("SUPERVISOR_TOKEN", env)
        self.assertEqual(env["HOME"], "/nonexistent")
        self.assertIn("Allow changes is off", said)

    def test_a_missing_option_stops_the_start(self):
        code, calls, said = self.start({**GOOD, "switch_address": None})
        self.assertEqual((code, calls.mock_calls), (78, []))
        self.assertIn("Switch address: required", said)


class Folder(unittest.TestCase):
    def test_it_holds_all_that_the_image_is_built_from(self):
        with tempfile.TemporaryDirectory() as folder:
            target = os.path.join(folder, "app")
            ha_app.build(target)
            for name in ("config.yaml", "Dockerfile", "run.py", "DOCS.md", "translations/en.yaml", "LICENSE", "NOTICE",
                         "agent/requirements.txt", "agent/dragoman.py", "agent/healthcheck.py", "agent/procurve.py"):
                self.assertTrue(os.path.isfile(os.path.join(target, name)), name)
            for name in ha_app.sources():
                with open(os.path.join(target, name), "rb") as fh:
                    self.assertNotIn(b"\r\n", fh.read(), name)
            with self.assertRaises(SystemExit):
                ha_app.build(target)

    def test_the_base_image_is_the_agents(self):
        base = [re.search(r"^FROM (\S+)", read(*path), re.M)[1] for path in (("agent", "Dockerfile"), ("homeassistant", "Dockerfile"))]
        self.assertEqual(*base)

    def test_every_option_has_a_label(self):
        schema = read("homeassistant", "config.yaml").split("\nschema:\n")[1]
        options = re.findall(r"^  (\w+):", schema, re.M)
        self.assertIn("allow_changes", options)
        self.assertEqual(options, re.findall(r"^  (\w+):", read("homeassistant", "translations", "en.yaml"), re.M))


if __name__ == "__main__":
    unittest.main()
