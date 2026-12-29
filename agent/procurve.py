"""Lets UniFi change an HP ProCurve 2824 or 2848 over SNMPv2c: the snmp backend with a write side (docs/procurve.md).

Changes three things only: VLANs per port (untagged and tagged), port on or off, port names. Switched on with
PROCURVE_CONTROL=1. It then only logs what it would change (dry run) until PROCURVE_APPLY=1 as well.

Has read a real 2824, but not yet changed one. How a ProCurve takes a VLAN change is from HP's manuals (a port is in at least one VLAN and
untagged in one at most) and from PacketFence's HP module, which moves ports on them: the old and the new VLAN go in one Set,
and the PVID is not written, the switch moves it itself. Every change is read back, so a switch that does otherwise gets its
old settings again.

It never deletes a VLAN, except one it made in a push that it is undoing, and it cannot save: `write memory` does.
"""

import logging
import os
import re
import time

import portcfg
from gs348t import EGRESS, ROW, UNTAGGED, GS348TBackend, bit, integer, name_op, octets, state_op, target
import snmp

log = logging.getLogger("dragoman.snmp")

# sysObjectID, from HP-ICF-OID: hpSwitchJ4903A (2824) and hpSwitchJ4904A (2848), which run the same software
MODELS = {"1.3.6.1.4.1.11.2.3.7.11.31": "2824", "1.3.6.1.4.1.11.2.3.7.11.32": "2848"}


def stranger(descr, oid):
    """Why the switch with this sysDescr and sysObjectID must not be written to; "" for a 2824 or 2848. Other ProCurves are
    strangers too: nobody has tried what a write does there."""
    if oid in MODELS or re.search(r"\bJ490[34]A\b", descr):
        return ""
    return (f"the switch does not say that it is a ProCurve 2824 or 2848 (J4903A, J4904A), but {descr[:80]!r} (sysDescr), "
            f"{oid or 'nothing'} (sysObjectID)")


def members(raw, v, now, joins=True):
    """The variables that write VLAN `v` as in `now`: a port joins before it is untagged there, and leaves after."""
    e, u = ((f"{column}.{v}", octets(n.to_bytes(raw.size))) for column, n in zip((EGRESS, UNTAGGED), now[v]))
    return [e, u] if joins else [u, e]


def moves(raw, old, new):
    """From the VLAN table `old` to `new`, both {VLAN: (egress, untagged)}. After every Set each port is in a VLAN and untagged
    in one at most: tagged ports join, then the untagged VLAN of one port after the other moves, then tagged ports leave."""
    ops, now = [], dict(old)
    for v in sorted(set(new) - set(old)):
        ops.append((f"VLAN {v}: create", [(f"{ROW}.{v}", integer(4))]))
        now[v] = (0, 0)
    for v, (e, u) in sorted(new.items()):
        if join := e & ~u & ~now[v][0]:
            now[v] = (now[v][0] | join, now[v][1] & ~join)
            ops.append((f"VLAN {v}: tagged ports join", members(raw, v, now)))
    for n, p in sorted(raw.bridge.items()):
        b = bit(raw.size, p)
        was, to = ({v for v, (e, u) in table.items() if e & u & b} for table in (now, new))
        if was == to:
            continue
        for v in was | to:
            now[v] = tuple(have & ~b | want & b for have, want in zip(now[v], new[v]))
        binds = [x for v in sorted(to - was) for x in members(raw, v, now)] + \
            [x for v in sorted(was - to) for x in members(raw, v, now, joins=False)]
        ops.append((f"port {n}: untagged VLAN {portcfg.ranges(to) or 'none'}", binds))
    for v in sorted(new):
        if now[v] != new[v]:
            ops.append((f"VLAN {v}: tagged ports leave", members(raw, v, new, joins=False)))
    return ops


def operations(want, raw):
    ops = moves(raw, raw.vlans, target(want, raw))
    for n, p in want.ports.items():
        if portcfg.clean_name(snmp.label(raw.alias[n])) != p.name:
            ops.append(name_op(raw, n, (p.name or "").encode()))
        if p.enabled != raw.on[n]:
            ops.append(state_op(raw, n, p.enabled))
    return ops


def restore(now, raw):
    """From what the switch runs `now` back to `raw`. VLANs made since then are deleted, last."""
    made = sorted(set(now.vlans) - set(raw.vlans))
    ops = moves(raw, now.vlans, {**raw.vlans, **{v: (0, 0) for v in made}})
    ops += [name_op(raw, n, raw.alias[n]) for n in raw.alias if raw.alias[n] != now.alias[n]]
    ops += [state_op(raw, n, raw.on[n]) for n in raw.on if raw.on[n] != now.on[n]]
    return ops + [(f"VLAN {v}: delete again", [(f"{ROW}.{v}", integer(6))]) for v in made]


class ProCurveBackend(GS348TBackend):
    prefix, title = "PROCURVE", "ProCurve 2800"
    reserved, vlan_count = (), 256

    @staticmethod
    def _settings():
        """By full name, so that a search for a setting finds where it is read (tests/test_settings.py)."""
        return {"APPLY": os.environ.get("PROCURVE_APPLY", "0"), "WRITE_COMMUNITY": os.environ.get("PROCURVE_WRITE_COMMUNITY", ""),
                "PROTECT": os.environ.get("PROCURVE_PROTECT", ""), "MAX_PORTS": os.environ.get("PROCURVE_MAX_PORTS", "8"),
                "MGMT_VLAN": os.environ.get("PROCURVE_MGMT_VLAN", "")}

    def _identify(self, descr, oid):
        return stranger(descr, oid)

    def _tables(self):
        raw = super()._tables()
        # Only a real bundle counts: a switch may give each port an aggregation of its own.
        raw.lag = sorted(n for ports in self._channels().values() if len(ports) > 1 for n in ports)
        return raw

    def fit(self, want, notes):
        """A ProCurve ends a port name at the first blank, so UniFi's get an underscore there."""
        want = super().fit(want, notes)
        ports = {n: p._replace(name=p.name.replace(" ", "_")) if p.name and p.name != self._live.ports[n].name else p
                 for n, p in want.ports.items()}
        if renamed := [n for n, p in ports.items() if p.name != want.ports[n].name]:
            notes.append(f"ports {renamed}: the switch allows no blanks in a port name, so they become underscores")
        self._want = want._replace(ports=ports)
        return self._want

    def _operations(self, want, raw):
        return operations(want, raw)

    def _restore(self, now, raw):
        return restore(now, raw)

    def save(self):
        """HP's MIBs name no command for it, so the log asks for it, once per change."""
        log.info("the agent cannot save on %s: until `write memory` is run on it, a restart may bring back its old settings", self.host)
        with open(self.saved, "w") as fh:
            fh.write(time.strftime("%Y-%m-%dT%H:%M:%S\n"))
        return True
