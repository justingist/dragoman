# Dragoman for ProCurve

Runs one HP ProCurve 2824 or 2848. **Changing a switch has only been tested on a simulated one.** Showing one, adopting it and copying
its settings into UniFi have worked on a real 2824. Keep the switch's console cable at hand.

## 1. Prepare the switch

On its command line:

    configure
    snmp-server community <read-name> operator restricted
    lldp run
    write memory

Choose a name of your own for `<read-name>`. A ProCurve comes with a community `public` that may write: once yours works, remove it
with `no snmp-server community public`. If you use `ip authorized-managers`, add the address of your Home Assistant machine.

Save a copy of `show running-config`.

## 2. Fill in the Configuration tab

Four options are needed: **Controller address**, **Switch address**, **Read community** and **Uplink port**. Leave **Allow changes** off.

## 3. Start it and adopt it

1. Start the app and open its Log tab. It should say `apply off (dry run)` and list `UniFi port 1` to `24`. `0 ports mapped` before that,
   and `HTTP 404` until you adopt it, are normal.
2. In UniFi, adopt the new switch. It appears as a USW Pro 24, because UniFi has no ProCurve; rename it as you like.
3. The log now lists how UniFi's defaults differ from the switch. They are held, so nothing happens to the switch. Do not follow the log's hint
   to set `FIRST_PUSH=apply`: it lets those defaults through.

## 4. Copy the switch's settings into UniFi

1. **Every VLAN on the switch must be a network in UniFi.** The log shows them as `native` and `tagged VLANs`. For a VLAN that UniFi does not route, choose
   the third-party gateway, so that UniFi adds no address or DHCP server. A new network may also reach your other UniFi switches,
   on ports that allow all VLANs.
2. **Every port needs an untagged VLAN on the switch.** `native None` in the log is a port without one.
3. Make an API key in UniFi and add these to **Extra settings**, then restart the app:

       CONTROLLER_URL=https://192.168.1.1
       CONTROLLER_API_KEY=...
       CONTROLLER_PIN=...

   The pin is the SHA-256 fingerprint of the console's certificate
   ([how](https://github.com/wmcparla/dragoman/blob/main/docs/seed.md)).
4. Wait for `wrote the switch's settings into the controller`, and then `the controller's config matches`. **From then on nothing is held
   any more**: with Allow changes on, what you set in UniFi goes to the switch.
5. Delete the key in UniFi and remove the three settings. The key is an administrator's, and is stored here in plain text.

## 5. Allow changes, when the log shows what you expect

    configure
    snmp-server community <write-name> manager unrestricted

List the ports that must not change in **Protected ports**: the uplink, and trunks to other switches. Put the community's name in **Write
community**, turn on **Allow changes**, and restart the app. Try one unused port first, and look at it on the
switch with `show vlans 20`.

- **Run `write memory` on the switch after a change.** The app cannot save for you, and a restart may undo what is not saved.
- **Eight VLANs is the switch's default limit.** To raise it: `max-vlans 32`, `write memory`, and restart the switch.
- **Blanks in port names become underscores.**
- **With a trunk group on the switch** (`trunk ... trk1`), every change is refused.
- If a change does not take, the old settings are written back, and the log says `NOT CONFIRMED`.
- **A new network in UniFi may be added to the trunk ports.** With protected ports, that whole config is refused until you exclude the network
  there.

## Extra settings

Any other [dragoman setting](https://github.com/wmcparla/dragoman/blob/main/docs/deploy.md), one `NAME=value` in each line. They are shown in
plain text. For a controller on another port: `INFORM_URL=http://192.168.1.1:8081/inform`.

## Good to know

- **Backups:** Home Assistant's backups contain the communities and the adoption. Protect them with a password.
- **Uninstalling** removes the adoption. Installed again, the app is a new switch to UniFi. To keep its identity, write its MAC down from the
  log first (`device US24PRO2 74:83:c2:...`), and set **Device MAC**.
- **While Home Assistant is off**, UniFi shows the switch as disconnected. The switch keeps working.
- **A UniFi update can break this.** You lose management, not the network.

## If something is wrong

| Log or symptom | What to do |
|---|---|
| The app is not in the store | Settings, System, Logs, Supervisor names the reason. Then "Check for updates" in the store again |
| `This app cannot start` | The line names the option to correct |
| `no SNMP answer` | Switch address, Read community, or `ip authorized-managers` on the switch |
| `inform failed` | Controller address, or a firewall between Home Assistant and port 8080 of the controller |
| `does not say that it is a ProCurve 2824 or 2848` | Another model answered. It is shown, never changed |
