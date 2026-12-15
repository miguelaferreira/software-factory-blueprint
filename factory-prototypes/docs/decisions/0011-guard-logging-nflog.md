# 0011 In-cell guard logs through NFLOG, not the kernel log

Date: 2026-12-15
Capability: "Keeping agents on the pipeline": logging every blocked attempt
Code: `shared/cell/cell-init.sh`, `shared/cell/cell_guard.py`
Supersedes: the logging mechanism in 0005 (layer 2). Its three layers and everything else in it stand.

## Status

Adopted for P1 on both runtimes.

## Context

In 0005 the guard's rules used the iptables `LOG` target, and a root
shipper read `/dev/kmsg`. That works when the cell has its own kernel
(Apple `container`). On Podman, cells share the VM's kernel. `/dev/kmsg`
doesn't exist in the cell and `dmesg` is refused. The kernel also drops
`LOG` messages from network namespaces other than the initial one, unless
a VM-wide sysctl is set.

## Options considered

| Option | Works in a rootless Podman cell | Works on Apple `container` | Notes |
|---|---|---|---|
| `LOG` + `/dev/kmsg` (0005) | No | Yes | Two mechanisms if kept for Apple |
| `LOG` + VM sysctl `nf_log_all_netns` + host-side reader | Partly | n/a | Changes the VM; mixes all cells' logs |
| `NFLOG` + netlink reader in the cell | Yes | Yes | Chosen: one mechanism |
| iptables counters only | Yes | Yes | No per-attempt target |

## Decision

The guard's last rules are `NFLOG --nflog-group 7 --nflog-prefix
FACTORY-BLOCK`, then `REJECT`. The root shipper binds NFLOG group 7 over a
netlink socket in the cell's own network namespace. It asks for the first
128 bytes of each packet and per-packet delivery (queue threshold 1, no
flush delay). It parses destination, port, protocol and uid, and sends each
one to the broker as `egress-blocked`, as before.

Per-packet delivery is required. With the kernel's defaults (100 packets
or one second), a cell that exits within a second loses its log. That is
exactly what happened in the first run of the stub suite.

The shipper writes a marker once it has bound the group. `cell-init`
waits for it and fails closed: no logging, no agent. When a network has
no IPv4 default route (an internal Podman network), the guard adds one
via the factory address, so attempts reach netfilter and get logged
instead of failing with "network unreachable".

## Consequences

- One logging mechanism for both runtimes, with no host or VM changes.
- Guard events are still only as trustworthy as the kernel the cell runs
  on: its own on Apple `container`, the shared VM kernel on Podman.
- The `CAP_SYSLOG` capability is no longer needed during init and was
  removed.

## Re-evaluate when

A runtime offers host-side per-packet network logging; the kernel removes
or restricts unprivileged NFLOG in user namespaces.
