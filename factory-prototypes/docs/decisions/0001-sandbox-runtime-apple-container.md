# 0001 Sandbox runtime: Apple container

Date: 2026-12-14
Capability: agent cell sandbox (Z2), evaluated as Deep tier
Adapter: `adapters/sandbox/apple_container` (interface `adapters/sandbox/interface.py`); candidate `adapters/sandbox/podman` (untested)

## Status

Adopted for P1 on the reference operator machine (Apple M2 Max, 32 GB, macOS 27.2.1).

## Context

P1 must show that an L1 operator machine can give an untrusted agent no path
out except the broker and the model gateway. The evaluation procedure names
two macOS candidates: Apple's native `container` tool and Podman. Docker is
excluded by operator preference.

## Options considered

| Option | Isolation | Network control | Status on the reference machine |
|---|---|---|---|
| Apple `container` 1.7.1 | One lightweight Linux VM per container (Virtualization.framework), own guest kernel | `network create --internal`: vmnet host-only, no route beyond the host | Installed, tested |
| Podman (podman machine) | All containers share one Linux VM | `--internal` bridge networks inside that VM | Not installed; adapter written, untested |
| Docker Desktop | One shared VM | Similar to Podman | Excluded (operator preference) |

## Decision

Apple `container` 1.7.1 (guest kernel 6.18.56, Kata 4.3.1 build). One VM per
cell gives each agent its own kernel, so a kernel exploit in one cell does
not reach another. A host-only network per run gives the cell no route to
the internet or the LAN at a layer outside the cell.

## Consequences

- Cells start in under a second and stop in about 0.3 s (see measurements).
- The host-only network still reaches every service on the host's bridge
  address. The in-cell guard (0005) closes those ports; without it the host's
  other listeners would be reachable.
- Host security software sees cell traffic. On the reference machine Little
  Snitch had to allow the control plane's Python to accept connections from
  the cell network.
- Apple silicon and macOS 26 or later only. Linux operators need another
  adapter (decided: macOS first, Linux later).
- Exit path: implement `SandboxRuntime` for another runtime and run
  `make p1-stub`. The Podman adapter is the first such candidate.

## Re-evaluate when

A new major `container` release; the Podman adapter passes the P1 suite; a
microVM runtime becomes available on macOS; any containment test fails.
