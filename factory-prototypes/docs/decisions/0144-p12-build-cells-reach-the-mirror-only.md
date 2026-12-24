# 0144 P12: a build cell reaches the mirror and nothing else

Date: 2026-12-21
Capability: build cell network (Z1)
Slug: `p12-build-cells-reach-the-mirror-only`
Builds on: 0056 point 3 (closes it), 0044 point 6
Code (planned): `prototypes/p15-test-integrity/src/p15/envs.py`, `adapters/environment/*/adapter.py`,
`shared/factory/{broker,netsvc}.py`, `prototypes/p12-package-path/src/p12/edge.py`

## Status

Adopted for P12. The warning in P15's README goes only if M10's probe passes on both runtimes.

## Context

Build cells run package managers on a lock an agent may have written, on the runtime's default network. They can reach
the internet and the operator's network.

## Options considered

| Option | Verdict |
|---|---|
| **A network per build of the kind agent cells have, with one route: the broker's port** | Chosen. The host firewall already covers that address range |
| The default network with a proxy setting | A setting isn't a boundary; the network stays open |
| No network: Z1 downloads the archives and mounts them | Good for `pip`, but `npm ci` wants a registry or a filled cache, and F2's resolver needs metadata |

## Decision

1. `Environments` gets an **edge**: something that gives a build cell its network and the mirror's address. Without one,
   a build fails with `no-route-to-a-mirror`. Nothing falls back to open egress, and the open network option leaves the
   build path.
2. **Build traffic is told apart from agent traffic.** Each build registers with a random token, and its mirror address
   is `/build/<token>/npm/…`. On the relay runtime every cell has the same peer address, so the address alone can't
   separate a build from the agent cell that asked for it. A build's token opens the two package prefixes and no other
   route; the model gateway doesn't know build networks at all.
3. Package managers get the mirror's address as an argument from the adapter. The lock still names the public
   registry, and its hashes are still checked by the installer.
4. The builder version goes up, so every environment is built again through the mirror.

## Consequences

- The gate image has no in-cell guard, so a build cell's blocked attempts fail but aren't logged. What stops them is the
  network's lack of a route and the host firewall.
- A suite that builds environments needs a mirror. Suites of earlier prototypes get one from their fixtures.
- The factory's tool locks go through the mirror too, so the tools are held to the same rules.

## Re-evaluate when

The probe finds a second address that answers, or the gate image gains a guard.
