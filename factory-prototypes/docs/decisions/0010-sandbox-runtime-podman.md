# 0010 Second sandbox runtime: rootless Podman with a per-run relay

Date: 2026-12-15
Capability: Agent cell sandbox (same contract as 0001)
Adapter: `adapters/sandbox/podman` (interface `adapters/sandbox/interface.py`); relay `shared/cell/relay.py`

## Status

Adopted for P1 as the second runtime, alongside Apple `container` (0001),
which it does not replace. Select it with `make p1-stub RUNTIME=podman`.

## Context

0001 chose Apple `container` and kept Podman as an untested candidate. A
second runtime shows that the sandbox contract is not shaped around one
tool, and gives a measured comparison: one VM per cell against one shared VM.

On macOS, Podman runs every container in a single Linux VM (the "podman
machine"). That changes two things the P1 design relies on:

- An `--internal` network ends at the VM. Unlike vmnet, it does not reach
  the operator host, so a cell on it cannot reach the gateway, broker or
  DNS sink at all. A probe confirmed this: from an internal network,
  `host.containers.internal`, 1.1.1.1 and every other address are
  unreachable. From Podman's default network the host is reachable at
  `host.containers.internal` (192.168.127.254, gvproxy), and that traffic
  arrives on the Mac's loopback.
- Cells share the VM's kernel and cannot read the kernel log, so the
  guard's logging moved to NFLOG (0011).

## Options considered

| Option | Blocking enforced outside the cell | Run attribution at the host | Notes |
|---|---|---|---|
| Cell on Podman's default network, in-cell guard only | No (guard only) | By address | Weaker containment |
| Cell on an internal network + per-run relay on both networks | Yes (internal network) | Loopback, one run at a time | Chosen |
| Control plane inside the VM | Yes | By address | Moves the gateway and its key into the shared VM |
| Rootful machine, host networking tricks | Varies | Varies | More privilege, no gain for P1 |

## Decision

- **Machine:** one rootless machine, `factory-p1`, libkrun VM, 4 CPUs,
  4096 MiB, 100 GiB sparse disk, Podman 6.2.1 (client and server), guest
  kernel 7.2.11-300.fc45.aarch64, netavark network backend. Each run's
  manifest records these settings and the VM's resident memory on the Mac,
  which is counted apart from the cells.
- **Connection:** the CLI talks to the machine's local API socket
  (`CONTAINER_HOST`), not SSH. Podman's SSH client fails on a newer key
  type in the operator's `~/.ssh/known_hosts`, and the socket needs no
  host changes.
- **Network per run:** `podman network create --internal --disable-dns`.
  There is no route out of the VM and no Podman resolver, so the factory's
  DNS sink is the cell's only resolver.
- **Relay per run:** a factory-owned container on the internal network and
  on Podman's default network. It runs `relay.py` from the cell image as
  uid 1000, with no capabilities and a read-only root filesystem. It
  forwards exactly gateway tcp/18080, broker tcp/18081 and DNS-sink
  udp/15353 to `host.containers.internal`. It opens sockets, never routes
  packets. The cell's `FACTORY_GW_IP` and resolver are the relay's
  address. The relay is removed with the network.
- **Attribution:** the host services see relayed traffic from 127.0.0.1, so
  a relayed run registers loopback as its peer. The orchestrator refuses to
  start a second relayed run while one is active. P1 runs cells one at a
  time.
- **Leftovers:** after every stop the check covers containers (cells and
  relays), networks, volumes and pods carrying the factory label.

## Consequences

- Blocking still holds outside the cell: the internal network has no route
  out, and the relay forwards only three ports. The host aliases
  (`host.containers.internal`, `host.docker.internal`) still resolve inside
  the cell through `/etc/hosts`, to gvproxy. Connecting to them is blocked
  and logged, and the stub tests both.
- Isolation is weaker than with Apple `container`: every cell shares one
  guest kernel. A kernel escape reaches every running cell and the VM.
- Cells start faster and use less memory each, because there is no VM per
  cell. The VM's own memory is a fixed cost, recorded separately.
- Concurrency (P7) needs attribution that doesn't depend on addresses, such
  as a per-run key the relay or gateway can check, before relayed runs can
  overlap.
- Exit path: drop the adapter. The interface and the suites are unchanged.

## Re-evaluate when

P7 needs concurrent cells; Podman gains a host-reachable internal network on
macOS; a kernel escape is published for the machine image; the operator
prefers one runtime.
