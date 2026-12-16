# 0018 Host firewall layer for Apple container: a pf anchor the operator installs

Date: 2026-12-15
Capability: cell egress enforcement (Z1), operator host
Code: `host/cell-firewall.sh`, `host/README.md`, `shared/factory/host_network.json`,
`shared/factory/host_firewall.py`, `adapters/sandbox/apple_container/adapter.py`
Evidence: `docs/measurements/p1-containment/20261215T210545Z-host-exposure-before.json`,
`docs/measurements/p1-containment/20261215T211923Z-host-exposure-after.json`

## Status

Adopted for P1 on Apple container, alongside 0005. Podman is unchanged: its
cells reach the host only through the per-run relay (0010).

## Context

0005 puts three layers in front of a cell: a host-only network, the in-cell
guard and the DNS sink. On Apple container the host-only network reaches
every port the Mac listens on, on all interfaces. Only the guard closes
them, and the guard runs on the cell's own guest kernel. An escape from that
kernel would see every service on the operator's machine.

Measured on the reference Mac (macOS 27.2.1), with the guard and DNS
redirect off, from inside a cell. The scan covered every TCP port, plus UDP
on the well-known ports and on every port the host listed:

| Reached before | Service |
|---|---|
| tcp 53 | mDNSResponder |
| tcp 5000, 7000 | ControlCenter (AirPlay receiver) |
| tcp 59094 | rapportd |
| tcp 18080, 18081; udp 15353 | the factory's gateway, broker and DNS sink |

Nothing answered over IPv6 at the host's link-local address. The other UDP
ports were silent.

Miguel approved a root-level host firewall rule on 15 Dec, on condition
that any team member can apply it easily, by running a script.

## Options considered

| Option | Closes the other host ports | Operator effort | Changes to the host |
|---|---|---|---|
| **pf anchor under `com.apple/*`, loaded by an operator script** | Yes, on the host's kernel | `sudo` once per boot | One anchor; pf enabled by reference token |
| Per-run relay, as on Podman (0010) | Yes: cells would reach only the relay | None | None; but Apple container has no network that reaches only a container, so the relay would sit on the same host-only network the cell does, and the host would still be reachable |
| Application Firewall (socketfilterfw) | Per application, not per source network | Per app | Global setting; it would also affect the LAN |
| Accept the gap | No | None | None |

## Decision

A pf anchor, `com.apple/100.factory.cells`, loaded by `host/cell-firewall.sh`:

- **One config file holds the range and the ports.**
  `shared/factory/host_network.json` names the cell subnet pools
  (`192.168.208.0/20`, `fdfa:c700:0:100::/56`) and the three ports. The
  Apple container adapter creates every cell network inside the pools, the
  factory's servers take their ports from the same file, and the script
  builds its rules from it.
- **The rules:** from the cell range, not on loopback, pass TCP to the
  gateway and broker ports and UDP to the DNS-sink port. Refuse and log
  everything else.
- **The system's own anchor point carries it.** `/etc/pf.conf` and every
  other rule stay untouched. pf is switched on with `pfctl -E`, which takes
  a reference; `uninstall` releases it with `pfctl -X`. The script refuses
  to run if the main ruleset lacks the `com.apple/*` anchor point, and on a
  macOS version not listed in the config.
- **Operators run it, with `sudo`; the factory never does.** The factory
  only reads a world-readable marker under `/var/run`, which the system
  clears at boot just as it forgets the anchor. The marker carries the
  hashes of the config and the script; if either has changed, `status`
  reports the installed copy as stale. Container suites warn when the
  marker is missing or stale. With `REQUIRE_HOST_FIREWALL=1` they refuse to
  run.

## Results

After `install`, with the guard and DNS redirect off:

- **Exposure:** a cell reaches tcp 18080, 18081 and udp 15353 only.
- **The filter's log** shows 65,567 refusals on the cell bridge, covering
  65,533 ports (every TCP port but the two factory ones), and none on
  loopback.
- **The stub suite passes 12/12** with `REQUIRE_HOST_FIREWALL=1`. The
  network-only test now expects no other host port to be reachable when the
  layer is installed.

## Consequences

- **First install blocked the Mac's own mDNS.** The cell range includes
  the Mac's own address on each cell bridge, and the Mac's own mDNS
  announcements from that address come back in on loopback (221 log
  entries). The rules now apply only off loopback.
- **IPv6 link-local is outside the rule.** Cells could reach the host's
  link-local address, whose source addresses aren't in the cell range.
  Nothing answered there before or after; the in-cell guard covers IPv6.
  If a host service starts answering on link-local, the rule needs an
  interface match.
- **Uninstall can't remove the anchor's name.** It restores pf's on or off
  state, the main ruleset, the anchor's rules and tables, `pflog0` and the
  marker. macOS keeps the emptied anchor's name in `pfctl -s Anchors` until
  reboot, and `pfctl` cannot delete it. It holds no rules.
- **Reboots drop the layer.** The operator reinstalls after each one. A
  LaunchDaemon could do it, but that would be a standing change to the host
  and is not part of this decision.
- **`netstat` needed a workaround.** It printed nothing when started from
  `make` or Homebrew's Python on the reference Mac, so the exposure test
  scans every TCP port from inside the cell and uses netstat only to name
  services, when bash can take the snapshot.

## Re-evaluate when

Apple container gains a network mode that reaches only a container, a new
macOS changes pf's anchor handling, or a host service answers on the
bridge's IPv6 link-local address.
