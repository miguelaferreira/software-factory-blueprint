# 0131 P11: the fetch sandbox is `sandbox-exec` with outbound network to one port and nothing else

Date: 2026-12-20
Capability: fetch sandbox (a process sandbox that allows outbound network only), P11 scope
Slug: `p11-fetch-sandbox-sandbox-exec`
Alongside: `p10-transform-sandbox-sandbox-exec` (0067) and `p10-deny-by-default-parser-sandbox` (0077), which
confine parsers with no network
Code (planned): `adapters/fetch_sandbox/interface.py`, `adapters/fetch_sandbox/macos_sandbox_exec/adapter.py`

## Status

Adopted for P11 on macOS. Written before the code.

## Context

The fetcher talks to servers the factory does not trust and parses their HTTP. It needs the network and must have
nothing else: no operator files, no keys, no way to start programs or reach system services. The parser sandbox's
contract is the opposite on the one point that matters (no network), so this is a second capability with its own
interface, not a flag on the first. No container may be started in P11.

## Options considered

| Option | Verdict |
|---|---|
| **`sandbox-exec`, deny by default, with a profile of its own** | Chosen. Already on the machine, already used for parsers, starts in milliseconds, no container |
| A flag on the parser sandbox adapter that allows network | One mistaken argument would give a parser the network |
| A container with a network | Ruled out for P11; and a container per fetch is slow |
| No sandbox, as in P10 | What P11 was asked to replace |

## Decision

1. Interface `FetchSandbox`: `run(command, *, readable, output, connect, limits) -> Outcome` and
   `self_test(canary_dir) -> SelfTest`, with `name`, `version` and `profile_hash`. `connect` is one remote: any
   address on one TCP port, or loopback on one port for tests. The outcome and limits types are the parser
   sandbox's.
2. The profile denies by default and allows: reading the interpreter, the worker's code and the certificate
   bundle; writing the output folder; outbound TCP to the one remote; what a Python process needs to start. It
   allows no Mach lookup, no process start other than the interpreter, no inbound network, no UDP, and no read
   under the operator's home beyond the code.
3. The process gets a clean environment and the parser sandbox's resource limits (CPU, memory, open files, wall
   clock).
4. **Self-test**, with a control run outside the sandbox that shows each attempt is otherwise possible: read a
   canary file under the operator's home; write outside the output folder; look up a name; connect to a port
   other than the allowed one; start another program. All five must be denied inside and allowed in the control,
   and a connect to the allowed port must succeed inside. If the self-test fails, nothing is fetched.
5. The profile's hash goes into M9's conditions.

## Consequences

- `sandbox-exec` is deprecated by its vendor and macOS only. The interface is what the factory depends on; a
  Linux adapter would use network namespaces and seccomp.
- The profile language matches a remote by port and by "any" or "localhost", not by address. So the sandbox
  allows any address on port 443, and it is the worker's own check and Z1's vetting that pin the address. A
  subverted worker could connect to another host on 443. It still has nothing to send but the page it fetched.
- No name lookup inside means record `p11-a-fetcher-of-one-hop-under-one-timer`'s split is required, not optional.

## Re-evaluate when

`sandbox-exec` is removed or stops enforcing a rule the self-test checks; the factory runs fetchers on Linux; the
profile language gains address matching.
