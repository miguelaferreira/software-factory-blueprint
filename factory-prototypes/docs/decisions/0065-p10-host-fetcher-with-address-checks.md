# 0065 P10 fetcher: a host process that pins the address it checked

Date: 2026-12-18
Capability: fetch (pipeline stage 3), P10 scope
Slug: `p10-host-fetcher-with-address-checks`
Builds on: 0003 (stdlib for Z1 code), 0009 (the broker's edge; the fetcher was left for later)
Code (planned): `prototypes/p10-token-economics/src/p10/fetch.py`, `src/p10/fetchpolicy.py`, `shared/factory/events.py`

## Status

Adopted for P10, with a recorded gap against the design (point 8).

## Context

The design's fetcher runs in a disposable Z3 sandbox, holds no secrets, blocks private and link-local addresses
after DNS resolution and on every redirect, caps redirects, size and time, and never runs fetched code. At L1 it
sits inside the operator's home or office network, so the address check is the control that matters.

P10 starts no containers. Its fetcher runs once, over a list the operator approved.

## Options considered

| Option | Address checked is the address used | Dependencies | Verdict |
|---|---|---|---|
| **`http.client` with the socket opened to the vetted IP, TLS verified against the host name** | Yes: one resolution, one connect | None | Chosen |
| `urllib.request` with a redirect handler that checks the host | No: it resolves again when it connects, so a name can answer public for the check and private for the connect | None | Rejected |
| `curl --resolve host:443:ip` as a subprocess | Yes | A binary whose version is the OS's | Works; less control over the size cap on compressed bodies, and one more parser of hostile headers |
| `requests` or `httpx` with a custom transport | Yes, with effort | Third-party code in Z1, against 0003 | Rejected |
| A headless browser | n/a | Runs JavaScript, against decision E | Out of scope |

## Decision

1. **Input.** Only URLs that are in `sources.json`, and only when `approval.json` matches its hash and verifies.
   `https` on port 443 only. No userinfo, no fragment sent.
2. **Resolution.** `getaddrinfo` once per request. Every returned address must be global: the fetcher refuses
   private, loopback, link-local (which covers the IPv4 metadata address), unique-local, carrier-grade NAT,
   multicast, reserved and unspecified ranges, IPv4-mapped IPv6 forms of any of those, and the NAT64 and 6to4
   prefixes that embed an IPv4 address. If any address of a name is refused, the name is refused. The socket is then
   opened to the first vetted address itself, with SNI and certificate checks against the host name.
3. **Redirects.** Followed by hand, at most 5. Each hop goes through points 1 and 2 again, and its host must be a
   catalogued host. `https` to `http` is refused.
4. **Limits.** 20 seconds per URL from first connect to last byte. 5 MB of body after decompression (gzip only,
   decoded incrementally, so a compressed bomb stops at the cap). Response headers capped at 64 KB. One request per
   second per host.
5. **What it sends.** `GET`, `User-Agent: docs-fetcher/1.0`, `Accept: text/html,text/plain;q=0.8`,
   `Accept-Encoding: gzip, identity`. No cookies, no referrer, no credentials, no conditional headers. Nothing about
   the operator, the project or the question.
6. **`robots.txt`** is fetched per host through the same checks and honoured for the fetcher's client name and `*`.
   A disallowed URL is recorded as `robots-disallowed` and not fetched.
7. **Outcomes** are stable codes in the manifest and the ledger: `fetched`, `not-in-catalogue`, `not-approved`,
   `address-refused`, `redirect-outside-catalogue`, `too-many-redirects`, `too-large`, `timeout`, `http-status`,
   `content-type` (anything but `text/html`, `application/xhtml+xml` or `text/plain`), `robots-disallowed`,
   `tls-error`, `already-fetched`. No retries: a failure is recorded once.
8. **Gap, accepted for P10 only.** The fetcher is a host process with the operator's rights, not a Z3 sandbox. It
   parses hostile response headers and decompresses hostile bodies in an unconfined process. This is acceptable only
   because every URL is on a list the operator read and signed, and because the fetcher does nothing with the body
   except hash and store it. The real pipeline must not inherit this.
9. **It runs once.** Every later step reads the frozen corpus. The dry run (`--dry-run`, the default) resolves
   nothing and prints what would be fetched.

## Consequences

- Sites that refuse unknown clients, need JavaScript to show anything, or sit behind a bot check come back as
  `http-status` or as an empty page. Both are counted (M2); neither is worked around.
- The address policy (`fetchpolicy.py`) is pure and unit-tested with literal addresses, names that resolve to mixed
  sets, and redirect chains, without touching the network.
- Core size counts `fetchpolicy.py` and the control flow of `fetch.py` as Z1 fetch control.
- Exit path: the same policy module moves into the Z3 fetcher; only the process boundary changes.

## Re-evaluate when

The fetcher takes URLs no operator has read (any on-demand use); a source needs HTTP/2 or a client hint to answer;
P11 or P13 builds the real stage 3.
