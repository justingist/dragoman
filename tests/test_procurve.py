"""Changing an HP ProCurve 2824 (agent/procurve.py) against a simulated one (tests/procurve_sim.py)."""
import itertools
import os
import random
import tempfile
import unittest
from unittest import mock

import tests.util
import gs348t
import portcfg
import procurve
import settings
import snmp
from tests.procurve_sim import ADMIN, ALIAS, EGRESS, PORTS, PVID, ROW, UNTAGGED, ProCurve, bitmap, mib
from tests.test_gs348t import cfg

TABLES = (EGRESS, UNTAGGED, ROW, PVID, ALIAS, ADMIN)
BUSY = {5: {"access": 20}, 6: {"access": 30}, 7: {"name": "Printer", "status": "disabled"}}


class Case(unittest.TestCase):
    def make(self, m=None, fail=lambda number, binds: 0, max_vlans=8, **env):
        self.sw = ProCurve(m, fail, max_vlans)
        self.addCleanup(self.sw.sock.close)
        state = tempfile.TemporaryDirectory()
        self.addCleanup(state.cleanup)
        env = {"SNMP_HOST": "127.0.0.1", "SNMP_PORT": str(self.sw.port), "SNMP_COMMUNITY": "public", "SNMP_UPLINK": "24",
               "PROCURVE_CONTROL": "1", "PROCURVE_APPLY": "1", "PROCURVE_WRITE_COMMUNITY": "write", **env}
        for patch in (mock.patch.dict(os.environ, env), mock.patch.object(gs348t, "CONFIRM", 0.2),
                      mock.patch.object(gs348t.time, "sleep", lambda s: None)):
            patch.start()
            self.addCleanup(patch.stop)
        backend = procurve.ProCurveBackend(state.name)
        backend.first.release()
        return backend

    def written(self):
        return {oid.rpartition(".")[0] for binds in self.sw.sets for oid, _ in binds}


class Changes(Case):
    def test_the_port_map_leaves_out_the_vlan_interface(self):
        b = self.make()
        b.read_config()
        self.assertEqual(b.ports, [str(i) for i in range(1, PORTS + 1)])

    def test_an_access_port_and_trunks(self):
        b = self.make()
        self.assertIs(b.apply(cfg({5: {"access": 20}})), True)
        live = b.read_config()
        self.assertEqual((live.ports[5].native, live.ports[5].tagged), (20, frozenset()))
        self.assertEqual((live.ports[24].native, live.ports[24].tagged), (1, frozenset({20})))
        self.assertEqual(self.sw.m[f"{PVID}.5"], 20)
        sent = len(self.sw.sets)
        self.assertIs(b.apply(cfg({5: {"access": 20}})), True)
        self.assertEqual(len(self.sw.sets), sent)      # settled
        self.assertIs(b.apply(cfg()), True)            # and back
        self.assertEqual(b.read_config().ports[5], portcfg.Port(tagged=frozenset({20})))

    def test_a_port_moves_in_one_set_of_the_old_and_the_new_vlan(self):
        """The four variables PacketFence sends, in its order."""
        b = self.make()
        self.assertIs(b.apply(cfg({5: {"access": 20}})), True)
        move = next(s for s in self.sw.sets if len(s) == 4)
        self.assertEqual([o for o, _ in move], [f"{EGRESS}.20", f"{UNTAGGED}.20", f"{UNTAGGED}.1", f"{EGRESS}.1"])
        others = set(range(1, PORTS + 1)) - {5}
        self.assertEqual([snmp.ports_in(v) for _, v in move], [set(range(1, PORTS + 1)), {5}, others, others])

    def test_the_pvid_is_never_written(self):
        b = self.make()
        self.assertIs(b.apply(cfg(BUSY, (1, 20, 30))), True)
        self.assertIs(b.apply(cfg({}, (1, 20, 30))), True)
        self.assertLessEqual(self.written(), {EGRESS, UNTAGGED, ROW, ALIAS, ADMIN})

    def test_the_uplink_keeps_its_untagged_vlan_after_every_write(self):
        b = self.make()
        self.assertIs(b.apply(cfg(BUSY, (1, 20, 30))), True)
        self.assertIs(b.apply(cfg({}, (1, 20, 30))), True)
        self.assertGreater(len(self.sw.states), 8)
        for m in self.sw.states:
            self.assertTrue(all(24 in ports for ports in self.sw.vlans(m)[1]))

    def test_name_and_state(self):
        b = self.make()
        self.assertIs(b.apply(cfg({7: {"name": "Printer", "status": "disabled"}}, (1,))), True)
        self.assertEqual(self.sw.sets, [[(f"{ALIAS}.7", b"Printer")], [(f"{ADMIN}.7", 2)]])
        self.assertIs(b.apply(cfg({}, (1,))), True)
        self.assertEqual((self.sw.m[f"{ALIAS}.7"], self.sw.m[f"{ADMIN}.7"]), (b"", 1))

    def test_blanks_in_a_name_become_underscores(self):
        b = self.make()
        with self.assertLogs("dragoman") as said:
            self.assertIs(b.apply(cfg({7: {"name": "Back office"}}, (1,))), True)
        self.assertEqual(self.sw.m[f"{ALIAS}.7"], b"Back_office")
        self.assertIn("ports [7]: the switch allows no blanks", "\n".join(said.output))
        sent = len(self.sw.sets)
        self.assertIs(b.apply(cfg({7: {"name": "Back office"}}, (1,))), True)
        self.assertEqual(len(self.sw.sets), sent)

    def test_a_name_with_a_blank_that_the_switch_has_stays(self):
        b = self.make(mib() | {f"{ALIAS}.7": b"Back office"})
        self.assertIs(b.apply(cfg({7: {"name": "Back office"}}, (1,))), True)
        self.assertEqual(self.sw.sets, [])

    def test_a_vlan_is_never_deleted(self):
        b = self.make(PROCURVE_MGMT_VLAN="untagged")
        self.assertIs(b.apply(cfg()), True)
        self.assertIs(b.apply(cfg({}, (1,))), True)
        self.assertEqual(self.sw.vlans()[20], (set(), set()))

    def test_ports_that_are_not_ours_keep_their_vlans(self):
        everyone = bitmap(range(1, 25))
        trunk = (int.from_bytes(everyone) | gs348t.bit(8, 49)).to_bytes(8)
        b = self.make(mib() | {f"{EGRESS}.1": trunk, f"{UNTAGGED}.1": trunk})
        self.assertIs(b.apply(cfg({5: {"access": 20}})), True)
        self.assertTrue(all(49 in ports for ports in self.sw.vlans()[1]))

    def test_nothing_is_saved_and_the_log_says_so_once_per_change(self):
        b = self.make()
        with self.assertLogs("dragoman.snmp") as said:
            b.apply(cfg({5: {"access": 20}}))
            b.apply(cfg({5: {"access": 20}}))
        self.assertEqual(sum("`write memory`" in line for line in said.output), 1)
        with self.assertLogs("dragoman.snmp") as said:
            b.apply(cfg())
        self.assertEqual(sum("`write memory`" in line for line in said.output), 1)

    def test_random_configs(self):
        """From any config to any other: the switch takes every single write, and reads back as asked."""
        rng = random.Random(2824)
        b = self.make(PROCURVE_MAX_PORTS="52", PROCURVE_MGMT_VLAN="untagged")
        for turn in range(25):
            vlans = (1, *rng.sample((10, 20, 30, 40, 50), rng.randint(0, 5)))
            text = cfg({n: {"access": rng.choice(vlans)} for n in rng.sample(range(1, 24), rng.randint(0, 12))}, vlans).split("\n")
            native = {}
            for n in rng.sample(range(1, 24), 5):      # trunks with another untagged VLAN and only some of the tagged ones
                native[n] = rng.choice(vlans)
                text += [f"switch.port.{n}.pvid={native[n]}"] + [
                    f"switch.vlan.{k}.port.{n}.mode={'untagged' if v == native[n] else rng.choice(('tagged', 'exclude'))}"
                    for k, v in enumerate(vlans, 1)]
            with self.subTest(turn=turn):
                self.assertIs(b.apply("\n".join(text)), True)
                self.assertTrue(all(b._live.ports[n].native == v for n, v in native.items()))
        self.assertEqual(len(self.sw.sets), len(self.sw.states))       # none refused


class Failures(Case):
    def test_every_failure_point_is_undone(self):
        b = self.make()
        self.assertIs(b.apply(cfg(BUSY, (1, 20, 30))), True)
        count = len(self.sw.sets)
        self.assertGreater(count, 6)
        for at in range(1, count + 1):
            with self.subTest(at=at):
                b = self.make(fail=lambda number, binds: 5 if number == at else 0)
                before = dict(self.sw.m)
                self.assertIs(b.apply(cfg(BUSY, (1, 20, 30))), False)
                self.assertEqual(self.sw.m, before)

    def test_a_switch_whose_pvid_does_not_follow_gets_its_old_settings_back(self):
        """The main thing no real switch has confirmed."""
        b = self.make()
        change = self.sw.change

        def stays(binds):
            pvid = {k: v for k, v in self.sw.m.items() if k.startswith(PVID + ".")}
            error = change(binds)
            self.sw.m = self.sw.m | pvid
            return error

        self.sw.change = stays
        before = dict(self.sw.m)
        self.assertIs(b.apply(cfg({5: {"access": 20}})), False)
        self.assertEqual(self.sw.m, before)

    def test_more_vlans_than_max_vlans(self):
        b = self.make(max_vlans=2)
        before = dict(self.sw.m)
        self.assertIs(b.apply(cfg({}, (1, 20, 30))), False)
        self.assertEqual(self.sw.m, before)

    def test_a_restricted_write_community(self):
        with mock.patch.object(snmp, "TIMEOUT", 0.1):
            b = self.make(PROCURVE_WRITE_COMMUNITY="public")
            before = dict(self.sw.m)
            with self.assertLogs("dragoman.snmp") as said:
                self.assertIsNot(b.apply(cfg({7: {"name": "x"}}, (1,))), True)
        self.assertEqual(self.sw.m, before)
        self.assertIn("write community", "\n".join(said.output))


class Refusals(Case):
    def refused(self, config, words, m=None, **env):
        b = self.make(m, **env)
        before = dict(self.sw.m)
        with self.assertLogs("dragoman") as said:
            self.assertIsNot(b.apply(config), True)
        self.assertEqual((self.sw.sets, self.sw.m), ([], before))
        self.assertIn(words, "\n".join(said.output))

    def test_what_would_cut_the_agent_off(self):
        self.refused(cfg({24: {"status": "disabled"}}), "would be turned off")
        self.refused(cfg({24: {"access": 20}}), "untagged VLAN would change")
        self.refused(cfg({}, (20,)), "untagged VLAN would change")
        self.refused(cfg({5: {"access": 20}}), "has no link", mib() | {f"{snmp.IF}.8.24": 2})
        tagged = mib() | {f"{ROW}.20": 1, f"{EGRESS}.20": bitmap([24]), f"{UNTAGGED}.20": bytes(8)}
        self.refused(cfg({}, (1,)), "PROCURVE_MGMT_VLAN", tagged)
        self.refused(cfg({}, (1,)), "would lose VLAN 20", tagged, PROCURVE_MGMT_VLAN="20")

    def test_the_limits_of_the_owner(self):
        self.refused(cfg({3: {"access": 20}}), "PROCURVE_PROTECT", PROCURVE_PROTECT="1-4")
        self.refused(cfg({n: {"access": 20} for n in range(1, 10)}), "PROCURVE_MAX_PORTS")

    def test_a_trunk_group(self):
        """HP's `trunk`: LACP ports with one aggregation, or a static one, whose ports are no bridge ports of their own."""
        self.refused(cfg({3: {"access": 20}}), "link aggregation", mib() | {f"{gs348t.LAG_OF}.{n}": 290 for n in (9, 10)})
        static = {k: v for k, v in mib().items() if k not in (f"{snmp.D1D}.1.4.1.2.9", f"{PVID}.9")}
        self.refused(cfg({3: {"access": 20}}), "missing from the bridge port table", static)

    def test_an_aggregation_for_each_port_is_none(self):
        b = self.make(mib() | {f"{gs348t.LAG_OF}.{n}": 200 + n for n in range(1, 25)})
        self.assertIs(b.apply(cfg({5: {"access": 20}})), True)

    def test_another_switch_is_never_written_to(self):
        for model, descr in (("1.3.6.1.4.1.11.2.3.7.11.45", b"ProCurve J9021A Switch 2810-24G, revision N.11.15"),
                             (gs348t.MODEL, b"GS348T"), ("1.3.6.1.4.1.11.2.3.7.11.3", b"")):
            for config in (cfg({5: {"access": 20}}), cfg({}, (1,))):
                b = self.make(mib(model, descr))
                with self.subTest(descr=descr), self.assertLogs("dragoman.snmp") as said:
                    b.apply(config)
                self.assertEqual(self.sw.sets, [])
        self.assertIn("does not say that it is a ProCurve 2824", procurve.stranger("ProCurve J9021A", ""))
        for oid, descr in itertools.product(procurve.MODELS, ("", "anything")):
            self.assertEqual(procurve.stranger(descr, oid), "")
        self.assertEqual(procurve.stranger("HP J4904A ProCurve Switch 2848", ""), "")


class DryRun(Case):
    def test_nothing_is_sent_and_the_log_says_what_would_be(self):
        b = self.make(PROCURVE_APPLY="0")
        self.assertIsNone(b.writer)
        with self.assertLogs("dragoman.snmp") as said:
            self.assertIs(b.apply(cfg({5: {"access": 20}})), True)
        self.assertEqual(self.sw.sets, [])
        self.assertIn("would send: port 5: untagged VLAN 20", "\n".join(said.output))

    def test_it_is_the_default(self):
        with mock.patch.dict(os.environ):
            b = self.make()
            del os.environ["PROCURVE_APPLY"]
            self.assertFalse(procurve.ProCurveBackend(os.path.dirname(b.saved)).apply_enabled)
        self.assertEqual(settings.BY_NAME["PROCURVE_APPLY"].default, "0")
        self.assertEqual(settings.BY_NAME["PROCURVE_CONTROL"].default, "0")

    def test_the_first_config_after_an_adoption_is_held(self):
        b = self.make()
        b.first.adopted()
        self.assertIsNot(b.apply(cfg({5: {"access": 20}})), True)
        self.assertEqual(self.sw.sets, [])


class Settings(unittest.TestCase):
    def check(self, **env):
        base = {"DEVICE_BACKEND": "snmp", "DEVICE_MAC": "74:83:c2:00:00:25", "SNMP_HOST": "192.0.2.10", "SNMP_COMMUNITY": "ro",
                "INFORM_URL": "http://192.0.2.1:8080/inform"}
        return "\n".join(settings.validate(base | env)[0])

    def test_what_is_needed(self):
        good = {"PROCURVE_CONTROL": "1", "SNMP_UPLINK": "24"}
        self.assertEqual(self.check(**good), "")
        self.assertEqual(self.check(**good, PROCURVE_APPLY="1", PROCURVE_WRITE_COMMUNITY="rw"), "")
        self.assertIn("SNMP_UPLINK: required with PROCURVE_CONTROL=1", self.check(PROCURVE_CONTROL="1"))
        self.assertIn("PROCURVE_WRITE_COMMUNITY: required", self.check(**good, PROCURVE_APPLY="1"))
        self.assertIn("not possible without PROCURVE_CONTROL=1", self.check(PROCURVE_APPLY="1", PROCURVE_WRITE_COMMUNITY="rw"))
        self.assertIn("GS348T_CONTROL and PROCURVE_CONTROL: set only one", self.check(**good, GS348T_CONTROL="1"))


if __name__ == "__main__":
    unittest.main()
