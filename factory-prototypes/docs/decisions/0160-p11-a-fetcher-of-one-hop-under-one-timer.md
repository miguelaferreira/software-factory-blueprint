# 0160 P11: a fetcher that makes one hop per process, under one timer for the whole exchange

Date: 2026-12-20
Capability: fetch (pipeline stage 3: control in Z1, the fetch itself in Z3), P11 scope
Slug: `p11-a-fetcher-of-one-hop-under-one-timer`
Builds on: `p10-host-fetcher-with-address-checks` (0065), `p10-fetch-deadline-and-conditions` (0079),
`p10-a-read-that-returns-when-bytes-arrive` (0084, whose point 4 this closes)
Code (planned): `prototypes/p11-reader/src/p11/fetcher/worker.py`, `fetcher/control.py`, `tests/test_unit_fetcher.py`

## Status

Adopted for P11. No real page is fetched: the corpus stays frozen, and every test uses a server on loopback.
Written before the code.

## Context

P10's fetcher is a host process. Its deadline bounds each read of the body; the status line and headers can be
dripped past it (0084 point 4, with the fix named: one timer from connect to the last body byte that closes the
socket, with expiry checked after every read). The pipeline doc puts the fetcher in its own sandbox with no
secrets and no task data, and says it blocks private addresses after DNS resolution.

On macOS a name lookup goes through a system service reached over Mach. A sandbox with no Mach services cannot
resolve names.

## Options considered

| Question | Option | Verdict |
|---|---|---|
| Who resolves | **Z1 resolves once, vets every address with P10's policy, and gives the fetcher one vetted address** | Chosen. The sandbox needs no Mach service; the checked address is the used address; a second DNS answer has nowhere to go |
| | The fetcher resolves, with the lookup service allowed | Opens a Mach service to a process that talks to hostile servers, and the brief rules it out |
| Redirects | **The fetcher returns the status and `Location`; Z1 checks the target as a new request and starts a new fetcher** | Chosen. One hop per process: a redirect cannot steer a process that is already connected |
| The deadline | **One watchdog timer started before connect; when it fires it closes the socket; every phase checks expiry after it returns** | Chosen, as 0084 point 4 says. A forced close is then never taken for the end of a body |
| | A shrinking timeout per read | What P10 had; the sum of bounded reads is not bounded where the library loops |
| A second bound | **Z1 kills the process at the deadline plus a grace period** | Chosen. The timer is the fetcher's own; a fetcher that is broken or subverted is still stopped |
| HTTP parsing | **The stdlib's `http.client` over a socket the fetcher opens itself** | Chosen. The timer owns the socket, so the library's own waits end when it closes |

## Decision

1. **Control (Z1)** takes a URL and a set of allowed hosts. Per hop: `fetchpolicy.check_url`; resolve the name
   once; `fetchpolicy.vet_addresses`; start the worker under the fetch sandbox with a job on standard input (host,
   path, address, port, deadline, size cap); wait at most deadline plus 2 s, then kill; read `result.json`
   against a fixed shape; on a redirect, `fetchpolicy.next_hop` and another hop, at most five.
2. **Worker (Z3)** checks the address again with the same policy, starts the timer, connects to that address
   only, does TLS with the host's name, sends one GET, reads the status line, headers and body with `read1`, and
   checks the timer after each step. It writes the body to its output folder and `result.json`: an outcome code,
   status, three headers (`location`, `content-type`, `content-encoding`), size, and the seconds each phase took.
3. The deadline covers connect, TLS, status line, headers and body: 20 s by default, as in P10. One deadline
   covers all hops of a request.
4. The worker's environment is empty of secrets: a fixed `PATH` and locale, nothing else. Its job holds no task
   data: not the question, not the cell, not the purpose.
5. Size: the body cap applies to bytes after decompression, as in P10; headers over 64 KB are refused.
6. **Tests, each with a real socket on loopback**: a server that drips the status line; one that drips headers;
   one that drips the body; one that accepts and never answers the TLS hello; a redirect to a private address and
   to a name that resolves to one; a name whose answer changes between the check and the connect; an oversized
   body. For tests only, the control can be built with a loopback address and port and with TLS off; those
   settings come from the test, never from a URL.
7. M9: for each drip case, seconds to give up against the deadline (pass: within 0.5 s of it); each refused
   address case with its code; the sandbox self-test.

## Consequences

- A process per hop costs an interpreter start per request, about what P10 measured for an empty transform worker.
- The fetcher cannot follow a redirect on its own even if subverted, and cannot look anything up.
- The drip tests for status line, headers and body run without TLS, since the stdlib cannot make a certificate.
  The timer works on the socket under TLS, so it is the same mechanism, and the silent-handshake test covers the
  TLS phase. This is said in M9.
- The pipeline doc's "blocks private and link-local addresses after DNS resolution" reads as if the fetcher does
  both. Here Z1 resolves and both check. Reported as a place the doc is underspecified.

## Re-evaluate when

The fetcher moves to a platform whose sandbox can allow name lookups alone, or a source needs connection reuse
across hops for cost.
