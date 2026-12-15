# 0005 Cell egress enforcement: host-only network, in-cell guard, DNS sink

Date: 2026-12-14
Capability: "Keeping agents on the pipeline": native tools and shell in the sandbox
Code: `shared/cell/cell-init.sh`, `shared/cell/cell_guard.py`, `shared/factory/dnssink.py`

## Status

Adopted for P1.

## Context

The design asks that the sandbox network have routes only to the broker and
the model gateway, with no resolver except the factory's, enforced outside
the sandbox, and that every blocked attempt be logged. On macOS the host
packet filter (pf) needs root and changes system state outside the repository.

## Options considered

| Option | Enforced at | Logs each attempt | Needs host changes |
|---|---|---|---|
| Host-only network alone | vmnet, outside the cell | No | No |
| Host pf rules per run | Host kernel | Yes (pflog) | Yes, root |
| Host-only network + in-cell netfilter guard + DNS sink | vmnet outside; guard in the guest kernel | Yes | No |
| Egress proxy container on two networks | A sidecar VM | Partly | No |

## Decision

Three layers:

1. **Host-only network per run** (`container network create --internal`). Set
   by the Z1 provisioner, outside the cell. No route beyond the host.
2. **In-cell guard.** `cell-init.sh` runs as root before the agent. It installs
   iptables and ip6tables OUTPUT rules that allow only the gateway, the
   broker and the DNS sink, then log and reject everything else. It adds an
   IPv6 route so IPv6 attempts reach netfilter (and are logged) instead of
   failing silently in the kernel. A root-owned shipper forwards each
   rejection to the broker. The agent then runs as uid 1000 with no
   capabilities, an empty bounding set and `no_new_privs`, so it cannot
   change the rules or stop the shipper. The guard fails closed: no guard,
   no agent.
3. **DNS sink.** The cell's resolver is the host address. The guard DNATs
   those queries to the factory's sink on udp/15353, which logs every name
   and answers NXDOMAIN without recursing. Port 53 on the host is held by
   another resolver, and the redirect means a cell never talks to it.

## Consequences

- Blocking does not depend on the guest kernel: layer 1 holds even if the
  guard is subverted. Per-attempt logging and the closing of the host's
  other ports do depend on the guest kernel. Guard events are labelled
  `cell-guard`, carry a per-cell token the agent cannot read, and are only as
  trustworthy as the guest kernel.
- Filesystem denials (writes to the read-only harness) are not logged one by
  one. They are proven by host-side hashes before and after the run.
- Exit path: replace layer 2 with host pf rules (root) or a microVM runtime
  with host-side network policy, keeping the same ledger events.

## Re-evaluate when

A guest kernel escape is published for the runtime; the operator accepts a
root-installed pf anchor; L2 (remote cells).
