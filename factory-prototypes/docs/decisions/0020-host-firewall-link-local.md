# 0020 Host firewall: IPv6 link-local closed by cell MAC; 0018's IPv6 result withdrawn

Date: 2026-12-16
Capability: cell egress enforcement (Z1), operator host
Supersedes: 0018 on IPv6 link-local (its Context line "Nothing answered over
IPv6" and its consequence "IPv6 link-local is outside the rule"). The rest of
0018 stands.
Code: `shared/factory/network_probe.py`, `prototypes/p1-containment/tests/test_host_exposure.py`,
`shared/factory/host_network.json` (`cell_mac_prefix`, `cell_link_local_v6`),
`shared/factory/host_firewall.py`, `host/cell-firewall.sh`,
`adapters/sandbox/apple_container/adapter.py` (`start_cell`)
Evidence (`docs/measurements/p1-containment/`):
`20261216T113113Z-host-exposure-no-firewall.json` and `20261216T124119Z-host-exposure-no-firewall.json` (no firewall),
`20261216T125233Z-host-exposure-old-rule.json` (0018's rules),
`20261216T125709Z-host-exposure-new-rule.json` (the first attempt, which failed),
`20261216T130544Z-host-exposure-mac-rule.json` (this decision),
`20261216T130722Z-stub-apple-container.json` (stub suite with the firewall required)

## Status

Adopted for P1 on Apple container. Podman cells reach the host only through
their per-run relay (0010); nothing changes there.

## Context

0018 noted that a cell can reach the host's IPv6 link-local address on its
bridge, outside the firewall rule, and reported that nothing answered there.
That result was wrong. The measurement never sent a packet over IPv6, for two
reasons:

- **The probe dropped the address's scope.** It passed `fe80::…%eth0` to
  `connect()` as text. The cell's Linux Python drops the `%eth0` and fails with
  EINVAL. The port scan counts every error as closed, so it reported nothing
  rather than failing.
- **It probed too early.** A cell's link-local address stays "tentative" for
  some seconds after start, until duplicate address detection ends. Until
  then the guest cannot send from it.

The probe and the scan now resolve the address with `getaddrinfo`, which keeps
the scope. The exposure test waits until the cell's link-local address is
usable and records that it did. It also starts a TCP and UDP listener on the
host's link-local address on the cell's bridge, so there is always something
to reach.

Measured again on the reference Mac (macOS 27.2.1), with the guard and DNS
redirect off:

| Firewall | IPv4: reached | IPv6 link-local: reached |
|---|---|---|
| None | tcp 53, 5000, 7000, 59094 and the factory's 18080, 18081, udp 15353 | tcp 53, 5000, 7000, 59094, and the test listener (TCP and UDP) |
| 0018's rules | factory ports only | tcp 53, 5000, 7000, 59094, and the test listener |
| First attempt (bridge group) | factory ports only | tcp 53, 5000, 7000, 59094, and the test listener |
| This decision | factory ports only | nothing |

The services on IPv6 are mDNSResponder (DNS), ControlCenter (AirPlay) and
rapportd, the same ones 0018 closed over IPv4. The factory's own ports listen
on IPv4 only. A second run with no firewall gave the same IPv6 result; IPv4
59094 answered in one run of the two.

## Options considered

1. **Block link-local on the cell bridges by interface.** pf matches
   interface groups, not name prefixes, so the rule went on the `bridge`
   group, with `bridge0` (Thunderbolt) passed afterwards. This was built and
   measured, and it did not work. pf's counters showed the block evaluated
   73,984 times and matching no packet: the per-run cell bridges
   (`bridge101` and up) did not carry their traffic under that group. It would
   also have cut other virtual machines on vmnet bridges off from the Mac's
   link-local address.
2. **Block link-local on every interface except a list.** This would cut
   AirDrop (`awdl0`), Thunderbolt networking and the LAN off from link-local
   services on the Mac.
3. **Give every cell a MAC under a factory prefix, and add the link-local
   range that prefix yields to the cell table.** Linux derives a link-local
   address from the MAC (EUI-64), so the range is known in advance. No
   interface names are involved, and nothing else on the Mac is affected.
4. **Accept the gap and rely on the in-cell guard.** The layer exists for the
   case where the guard has gone.

## Decision

Option 3.

- `host_network.json` holds the MAC prefix `02:fa:c7` (locally administered,
  so no hardware vendor uses it) and the range it yields,
  `fe80::fa:c7ff:fe00:0/104`. A unit test checks the range is the one the
  prefix yields, using a derivation pinned to an address seen in a cell.
- The Apple container adapter starts every cell with
  `--network <name>,mac=02:fa:c7:xx:xx:xx`, with a random last three bytes.
  A cell started that way got `fe80::fa:c7ff:fe01:203` for MAC
  `02:fa:c7:01:02:03`.
- The firewall's cell table holds the range beside the two subnets. The
  existing quick rules apply to it unchanged: the three factory ports pass,
  everything else is blocked and logged.

## Results

With these rules installed, a cell with the guard off reached only tcp 18080,
18081 and udp 15353, all over IPv4. Over IPv6 link-local it reached nothing,
not the Mac's services and not the test listener. The test asserted both. The
stub suite then passed 12/12 with `REQUIRE_HOST_FIREWALL=1`.

The stub record is marked dirty. The only difference from commit 32cd3de was
an untracked copy of 0018's script, kept in `host/` to measure the old rules
and deleted afterwards.

## Consequences

- **0018's "after" measurement was incomplete.** IPv4 was closed as it said,
  but IPv6 link-local was open the whole time.
- **The layer relies on the cell's source address,** as the subnet rules do.
  A guest that escaped its own kernel could change its MAC, as it could change
  its IPv4 address. The design's answer is the same for both: vmnet, below
  the guest, would have to enforce source addresses. Apple container doesn't
  expose that.
- **The firewall must be reinstalled after this change** (`sudo
  host/cell-firewall.sh install`). A firewall installed from 0018's version
  shows as stale, and `REQUIRE_HOST_FIREWALL=1` refuses to run with it.
- **Other virtual machines on the Mac are unaffected.** Their MACs are not
  under the prefix.
- **IPv4 link-local (169.254/16) is not covered.** The host has no such
  address on the cell bridges, so there is nothing to reach. This should be
  measured if that changes.

## Re-evaluate when

- Apple container stops honouring `mac=`, or a guest kernel derives
  link-local addresses another way (stable-privacy addresses, for one). The
  exposure test would show it.
- vmnet or Apple container offers source-address enforcement per network.
