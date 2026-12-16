# 0022 Host firewall: match the cell bridges by name, because a cell can forge its source

Date: 2026-12-16
Capability: cell egress enforcement (Z1), operator host
Supersedes: 0020's consequence "the layer relies on the cell's source address".
The rest of 0018 and 0020 stands, and their source-address rules stay as a
second match.
Code: `host/cell-firewall.sh`, `shared/factory/host_network.json`
(`cell_bridge_prefix`, `cell_bridge_first`, `cell_bridge_last`),
`shared/factory/host_firewall.py`, `prototypes/p1-containment/tests/test_forged_source.py`
(`make p1-forged-source`), `shared/factory/orchestrator.py` and
`prototypes/p1-containment/src/p1/session.py` (test-only cells)
Evidence (`docs/measurements/p1-containment/`):
`20261216T150537Z-forged-source.json` (0020's rules),
`20261216T151302Z-forged-source.json` (this decision),
`20261216T151626Z-host-exposure-bridge-rule.json`,
and the stub suite record at commit 18722bc with `REQUIRE_HOST_FIREWALL=1`.

## Status

Adopted for P1 on Apple container. Operators must reinstall the firewall
(`sudo host/cell-firewall.sh install`).

## Context

The host firewall exists for the case where the in-cell guard is gone. The
worst of those is an escape from the guest kernel, and an attacker with root
in the guest can change the cell's IPv4 address and MAC. 0018 and 0020 match
the cell's source address, so the question was whether vmnet forwards frames
with a forged source.

A test-only cell plays that attacker. The guard is off, and the test drives
root from outside the cell. Only `test_forged_source.py` may run such a cell,
and a unit test fails if any other test file asks for one. Listeners on the Mac
record every packet that arrives. This matters because a pf block and a dropped
frame look the same from inside the cell when replies go astray.

With 0020's rules installed:

| Case | IPv4 | IPv6 link-local |
|---|---|---|
| The cell's own addresses (control) | refused by pf | blocked |
| Source 10.200.0.7, outside the pools | **answered**: DNS, AirPlay and the listeners, both ways | not probed |
| Source 192.168.65.77, the default network's subnet | nothing arrived | not probed |
| MAC 02:11:22:33:44:55, outside the factory prefix | refused (the IPv4 address is still in the pool) | **answered**: DNS, AirPlay and the listener |

vmnet forwards frames with a forged IPv4 source and with a forged MAC. With a
forged IPv4 source, the Mac sent its replies back out the same bridge, so the
attacker got full TCP sessions.

## Options considered

1. **Match the destination.** The Mac accepts packets for any of its own
   addresses, whichever interface they arrive on. A cell could address the
   Mac's LAN address or another bridge's address, so there is no destination
   list to close.
2. **Match the `bridge` interface group.** 0020 measured it: pf matched none
   of the per-run cell bridges.
3. **Match the cell bridges by name.** vmnet names per-run networks
   `bridge101` and up. `bridge100` is Apple container's default network. pf
   has no name prefixes, so every name in a configured range is listed.
4. **Have vmnet enforce source addresses.** Apple container doesn't expose it.

## Decision

Option 3. Before the source-address rules, the anchor holds three rules for
the bridges `bridge101` to `bridge199`, taken from `host_network.json`: the
factory's two TCP ports and its UDP port pass from any source, and everything
else is blocked and logged. The source-address rules (0018, 0020) stay as a
second match.

## Results

With these rules installed:

- **Forged sources:** every case was blocked. No packet from a forged source
  arrived at the Mac's listeners, and nothing answered, over IPv4 or IPv6
  link-local. The test asserted it. The cell's bridge was `bridge101`, within
  the configured range.
- **pf honours a rule for an interface that does not exist yet.** The cell
  bridge is created per run, after the rules load, and the rule still matched
  it.
- **Exposure test:** with the guard off, a cell reached only tcp 18080, 18081
  and udp 15353 over IPv4, nothing over IPv6 link-local, and not the
  link-local listener.
- **Stub suite:** 12/12 with `REQUIRE_HOST_FIREWALL=1`. Blocking everything
  else on a cell bridge does not stop cells from coming up.

## Consequences

- **The layer now holds against a forged source** for cells on a bridge in
  the configured range, which is the case the layer exists for.
- **It depends on vmnet's names.** If a cell's network landed outside
  `bridge101` to `bridge199`, only the source-address rules would apply to it,
  and a forged source would get through again. The forged-source test
  records whether the bridge is in range, and the exposure test records the
  bridge's name. The factory does not yet refuse to run a cell outside the
  range. That check
  belongs with the adapter, which creates the network.
- **Other virtual machines on the Mac could be caught.** Software that also
  uses vmnet, Docker Desktop or UTM for example, may get bridges in the range.
  Its guests would then reach only the factory's three ports on the Mac while
  the firewall is installed. Narrow the range in `host_network.json` if that
  matters on an operator's machine.
- **IPv4 link-local (169.254/16)** is now covered on the cell bridges too,
  since the bridge rules match any source.
- **The rules grew from 3 to 6.** pfctl expands each bridge list into one rule
  per name, about 300 rules in all.

## Re-evaluate when

- vmnet changes how it names bridges, or pf starts matching the `bridge`
  group for them.
- Apple container offers source-address enforcement per network. That would
  make the list of names unnecessary.
- The factory adapter learns its network's bridge name. It should then refuse
  a bridge outside the range.
