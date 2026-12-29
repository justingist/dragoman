# HP ProCurve 2824 and 2848: changing one from UniFi

> **A starting point, off by default. Showing, adopting and copying the settings into UniFi have worked on one 2824; changing a
> switch has only been tested on a simulated one.** The changes were written from HP's manuals and MIB, and from how PacketFence
> changes VLANs on ProCurves. Try them on a port you can do without, and have the switch's console port at hand.

The `snmp` backend (`docs/snmp.md`) only shows a switch. With `PROCURVE_CONTROL=1` the controller can also change a ProCurve
2824 (J4903A) or 2848 (J4904A): VLANs per port, port on or off, and port names. HP's firmware stays on the switch.

## Setting it up

1. On the switch, add a read-only community and turn LLDP on (the topology needs it):

       configure
       snmp-server community <read-name> operator restricted
       lldp run
       write memory

   A ProCurve comes with a community `public` that may write. Once yours works, take it away: `no snmp-server community public`.
2. Keep a copy of the switch's config: `show running-config`.
3. Copy `examples/procurve.env`, set `SNMP_HOST` and `SNMP_UPLINK`, the port toward the router, and put `SNMP_COMMUNITY` in the
   secrets file. Start the agent and adopt the switch. Compare the ports, VLANs and clients in UniFi with the switch.
4. The agent now logs what it would change (`dry run, would send`). Make UniFi agree with the switch: with `CONTROLLER_URL` and
   a login (`docs/seed.md`) the agent does that; without it, set every port in UniFi by hand. The first config is held until they
   agree.
5. Only when the log shows what you expect, add a community that may write:

       snmp-server community <write-name> manager unrestricted

   Set `PROCURVE_WRITE_COMMUNITY` in the secrets file, then `PROCURVE_APPLY=1`.
6. Change one unused port in UniFi and look at it on the switch: `show vlans 20`, `show running-config`.

SNMPv2c sends the community in clear text, and this one can change anything on the switch. Keep it on a management network, and let
only the agent's host in with `ip authorized-managers`. That list also counts for telnet, SSH and the web page: put your own
computer in it as well.

## Before you add networks in UniFi

- **Eight VLANs is the default limit.** A config with more fails and is undone. Raise it first: `max-vlans 32`, `write memory`, and
  restart the switch. The 2800 series takes up to 256.
- **Port names have no blanks** on a ProCurve. "Back office" becomes `Back_office` on the switch.

- **Expect a new network on the trunk ports.** UniFi keeps a list of the networks a port leaves out, and a new one is not on it. Put the
  ports that must not change in `PROCURVE_PROTECT`: a config that adds the network there is refused until you exclude it in UniFi.
- **The switch's VLANs must be networks in UniFi** before its ports can be copied there. For a VLAN that something else routes, make a
  network without a gateway or DHCP server.

## Saving

**The agent cannot save.** HP's MIBs name no command for it, and whether the switch keeps a change made over SNMP through a restart is not known. After
a change, run `write memory` on the switch; the log reminds you. Until then a restart is probably also the way back.

## What it refuses

A config is refused whole, and the log says why:

- any switch that does not say it is a 2824 or 2848, neither by its `sysObjectID` nor by J4903A or J4904A in its description
- turning off the uplink, changing its untagged VLAN, or an uplink (`SNMP_UPLINK`) without a link
- taking a tagged VLAN off the uplink, unless `PROCURVE_MGMT_VLAN` says how the agent reaches the switch: `untagged`, or a VLAN
  number. It works as `GS348T_MGMT_VLAN` does (`docs/gs348t.md`); a wrong value can cut you off
- any change to a port in `PROCURVE_PROTECT`
- changing the untagged VLAN or the state of more than `PROCURVE_MAX_PORTS` ports at once
- a port without an untagged VLAN, even when the switch has it that way already: give it one on the switch first
- **a switch with a trunk group** (`trunk ... trk1`), LACP or static: nothing at all is changed on it

## How it changes a VLAN

- A port that moves to another untagged VLAN does so in a single write of both VLANs, so it is never in none and never untagged in two, which HP's manual
  forbids. The switch is expected to move the port's PVID itself.
- Every change is read back. If it did not take, the old settings are written back.
- A VLAN is made when UniFi has a network the switch does not, and never deleted.

## Proven, and not

On a simulated 2824: every change above, a random walk through 25 configs, and that a change that fails at any step is undone.

On one 2824, with a UniFi OS console (2026-12-29; software versions not recorded): the 24 ports, their VLANs and names were read, and the
console adopted the agent over the inform alone. Its default config was held, as it would have changed every port. With the missing
networks made in UniFi, `CONTROLLER_URL` had the agent write all 24 ports into the console, among them ports with tagged VLANs and
an untagged VLAN other than 1. The next config, three seconds later, matched the switch with nothing to change.

Not known, as no change has been sent to a real switch yet:

- whether it takes the writes as they are sent, and moves the PVID with the untagged VLAN. If not, the change is undone and the log
  says `NOT CONFIRMED`
- whether it makes a VLAN from its number alone. If not, make it on the switch first: `vlan 30`
- whether a change made over SNMP survives a restart without `write memory`
- which UniFi model fits best. The example's has 26 ports; the 2824 has 24

Please [report](https://github.com/wmcparla/dragoman/issues/new?template=hardware-report.md) what yours does, with its software version
(`show version`).
