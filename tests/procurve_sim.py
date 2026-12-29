"""A simulated HP ProCurve 2824 that answers SNMPv2c, for tests/test_procurve.py.

Its rules are HP's documented ones: a port is in at least one VLAN and untagged in one at most, a name has no blanks, eight
VLANs until `max-vlans` is raised, writes need an unrestricted community. That a Set counts as a whole and that the PVID follows
the untagged VLAN is what PacketFence's HP module relies on. The rest is a guess on the strict side, such as refusing a write to
the PVID. No real switch has been compared with it."""
import socket
import threading

import tests.util
import gs348t
import snmp
from snmp import D1D, D1Q, IF, IFX

PORTS, SIZE = 24, 8
WRONG_VALUE, INCONSISTENT, NOT_WRITABLE = 10, 12, 17
EGRESS, UNTAGGED, ROW, PVID, ALIAS, ADMIN = gs348t.EGRESS, gs348t.UNTAGGED, gs348t.ROW, gs348t.PVID, gs348t.ALIAS, gs348t.ADMIN


def oid_value(oid):
    return snmp.read_tlv(snmp.ber_oid(oid), 0)[1]


def bitmap(ports):
    return sum(gs348t.bit(SIZE, p) for p in ports).to_bytes(SIZE)


def mib(model="1.3.6.1.4.1.11.2.3.7.11.31", descr=b"ProCurve J4903A Switch 2824, revision I.10.77, ROM I.08.07"):
    m = {f"{snmp.UPTIME}.0": 100, f"{gs348t.DESCR}.0": descr, f"{gs348t.OBJECT}.0": oid_value(model)}
    for i in range(1, PORTS + 1):
        m |= {f"{IF}.2.{i}": b"%d" % i, f"{IF}.3.{i}": 6, f"{ADMIN}.{i}": 1, f"{IF}.8.{i}": 1, f"{IFX}.1.{i}": b"%d" % i,
              f"{IFX}.15.{i}": 1000, f"{ALIAS}.{i}": b"", f"{D1D}.1.4.1.2.{i}": i, f"{PVID}.{i}": 1}
    m |= {f"{IF}.2.65": b"DEFAULT_VLAN", f"{IF}.3.65": 53, f"{IF}.7.65": 1, f"{IF}.8.65": 1, f"{IFX}.1.65": b"DEFAULT_VLAN"}
    everyone = bitmap(range(1, PORTS + 1))
    return m | {f"{EGRESS}.1": everyone, f"{UNTAGGED}.1": everyone, f"{ROW}.1": 1}


def key(oid):
    return tuple(map(int, oid.split(".")))


class ProCurve(threading.Thread):
    def __init__(self, m=None, fail=lambda number, binds: 0, max_vlans=8):
        super().__init__(daemon=True)
        self.m, self.fail, self.max_vlans = m or mib(), fail, max_vlans
        self.sets, self.states = [], []      # every Set as [(OID, value)], and the tables after each that was taken
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.bind(("127.0.0.1", 0))
        self.port = self.sock.getsockname()[1]
        self.start()

    def vlans(self, m=None):
        """{VLAN: (egress, untagged)} as sets of ports."""
        m = m or self.m
        return {int(k[len(ROW) + 1:]): tuple(snmp.ports_in(m[f"{c}.{k[len(ROW) + 1:]}"]) for c in (EGRESS, UNTAGGED))
                for k in m if k.startswith(ROW + ".")}

    def change(self, binds):
        """0, or the SNMP error; the tables change only when the whole Set is good."""
        m = dict(self.m)
        for oid, v in binds:
            column, _, index = oid.rpartition(".")
            if column == ROW and v == 4 and oid not in m:
                m |= {oid: 1, f"{EGRESS}.{index}": bytes(SIZE), f"{UNTAGGED}.{index}": bytes(SIZE)}
            elif column == ROW and v == 6 and oid in m and index != "1" and not any(m[f"{EGRESS}.{index}"]):
                for c in (ROW, EGRESS, UNTAGGED):
                    del m[f"{c}.{index}"]
            elif column in (EGRESS, UNTAGGED):
                if oid not in m or len(v) != SIZE:
                    return INCONSISTENT
                m[oid] = v
            elif column == ALIAS and oid in m:
                if b" " in v or len(v) > 64:
                    return WRONG_VALUE
                m[oid] = v
            elif column == ADMIN and oid in m:
                if v not in (1, 2):
                    return WRONG_VALUE
                m[oid] = v
            else:
                return NOT_WRITABLE
        vlans = self.vlans(m)
        if len(vlans) > self.max_vlans or any(u - e for e, u in vlans.values()):
            return INCONSISTENT
        for p in range(1, PORTS + 1):
            plain = [v for v, (_, u) in vlans.items() if p in u]
            if not any(p in e for e, _ in vlans.values()) or len(plain) > 1:
                return INCONSISTENT
            if plain:
                m[f"{PVID}.{p}"] = plain[0]
        self.m = m
        self.states.append(m)
        return 0

    def run(self):
        while True:
            try:
                data, peer = self.sock.recvfrom(65535)
            except OSError:
                return
            _, (_, community), (kind, pdu) = snmp.items(snmp.read_tlv(data, 0)[1])
            number, _, bulk, (_, binds) = snmp.items(pdu)
            pairs = [[(t, v) for t, v in snmp.items(b)] for _, b in snmp.items(binds)]
            error, out = 0, binds
            if kind == 0xA3:
                if community != b"write":
                    continue        # a restricted community: the agent gets no answer
                self.sets.append([(snmp.text_oid(o[1]), snmp.value(*v)) for o, v in pairs])
                error = self.fail(len(self.sets), self.sets[-1]) or self.change(self.sets[-1])
            elif community == b"public":
                after, most = key(snmp.text_oid(pairs[0][0][1])), snmp.value(*bulk)
                rows = sorted((key(o), o, v) for o, v in self.m.items() if key(o) > after)[:most]
                out = b"".join(snmp.tlv(0x30, snmp.ber_oid(o) + (snmp.tlv(6 if o.startswith(gs348t.OBJECT + ".") else 4, v)
                                                               if isinstance(v, bytes) else snmp.ber_int(v))) for _, o, v in rows)
                if len(rows) < most:
                    out += snmp.tlv(0x30, snmp.ber_oid("1.3.9") + snmp.tlv(0x82, b""))
            else:
                continue
            answer = snmp.tlv(0xA2, snmp.tlv(2, number[1]) + snmp.ber_int(error) + snmp.ber_int(0) + snmp.tlv(0x30, out))
            self.sock.sendto(snmp.tlv(0x30, snmp.ber_int(1) + snmp.tlv(4, community) + answer), peer)
