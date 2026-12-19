# 0084 P10: a body read that returns when bytes arrive, on the socket the response really uses

Date: 2026-12-19
Capability: fetch control (Z1), P10 scope
Slug: `p10-a-read-that-returns-when-bytes-arrive`
Amends: `p10-fetch-deadline-and-conditions` point 1 (its timeout before every read stays; the read call and the
socket it is set on change). Review round 2, finding F1, brief L1.
Code (planned): `prototypes/p10-token-economics/src/p10/fetch.py`, `tests/test_unit_fetch.py`

## Status

Adopted for P10. No model spend. The corpus is not fetched again: it is frozen, and the fix is for whoever
reuses the fetcher. One part of the deadline is still not a wall-clock limit (point 4) and is left to P11.

## Context

`p10-fetch-deadline-and-conditions` set the socket timeout to the time left before each `response.read(16384)`.
The review found that this does not bound a read. Checked here against a local server on loopback, Python 3.12:

| What was tried, with 2 seconds allowed | Result |
|---|---|
| Body sent one byte every 0.5 s for 6 s; `read(16384)` | Returned after 6.0 s, when the server stopped |
| The same body; `read1(16384)` | Returned at once with the bytes that had arrived |
| `conn.sock` after `getresponse()`, when the response closes the connection | `None` |
| Status line and headers sent one byte every 0.5 s for 6 s; `getresponse()` | Returned after 6.0 s with status 200 |

Three separate things are wrong.

- **A buffered read.** `HTTPResponse.read(n)` goes through a buffered reader that calls `recv` until it has `n`
  bytes. Every `recv` gets the full timeout again. The review found this.
- **The timeout was set on nothing.** The fetcher asks for `Connection: close`. `http.client` then drops its own
  reference to the socket as soon as the headers are read, and the response keeps reading from it. The round-one
  code looked the socket up on the connection, found none, and set no timeout. So on a real connection the timeout
  never shrank. The unit test used a stand-in connection that always had a socket, so it passed.
- **The headers.** `getresponse()` reads the status line and headers through the same buffered reader, with the
  timeout the connection was opened with.

## Options considered

| Question | Option | Verdict |
|---|---|---|
| Body read | **`response.read1(CHUNK)`: at most one read of the socket, returns what has arrived** | Chosen, as the brief says. Works for plain and chunked bodies |
| | Keep `read(n)` with a smaller `n` | Still blocks until `n` bytes; `n = 1` is one system call per byte |
| Which socket | **Take the socket from the connection right after the request is sent, before the response is read, and set the timeout on that** | Chosen. It is the socket the response reads from, whether or not the connection keeps its reference |
| | Reach into the response for its socket | Private attributes of `http.client` |
| Headers | **Not fixed in P10; named here, with the fix** | Chosen. The fetcher is not run again in P10, and the fix is a timer for the whole exchange, which is a different design from a timeout that shrinks |
| | Build the timer now | More moving parts in a fetcher that has no more work to do; P11 builds the real stage 3 |
| Test | **A real `http.server`-style server on loopback that drips bytes, beside the stand-in test** | Chosen. Only a real socket shows either fault |

## Decision

1. The body loop reads with `response.read1(CHUNK)`.
2. The socket is taken from the connection after `request()` and before `getresponse()`, and the time left is set
   on it before every read. If there is no socket to take, the fetch is refused as a network error; it does not
   go on without a timeout.
3. Tests against a real server on loopback, with one second allowed: a body sent one byte every 0.3 s, and a body
   that sends three bytes and then nothing. Both must end as `timeout` within 1.5 s of wall clock. The stand-in
   test stays.
4. **Known gap, for P11.** The status line and headers can still be dripped past the deadline: each `recv` is
   bounded, their sum is not. `http.client` caps a header line at 65,536 bytes and the count at 100, so the
   stretch is long but finite. The fix is one timer for the whole exchange, from connect to the last body byte,
   that closes the socket when it fires, with the expiry checked after every read so a forced close is never
   taken for the end of a body.

## Consequences

- The corpus was fetched with a deadline that bounded neither the body nor the headers. None of the 249 rows in
  the manifest has the outcome `timeout` (229 fetched, 20 refused for status, content type, a redirect or
  robots), so no page was kept or dropped because of pacing and no result changes. A hostile server among the 72
  catalogued hosts could have held a fetch open; the fetch ledger does not record how long each one took.
- `read1` returns short reads, so the loop runs more often on slow connections. The size cap and the gzip
  handling work on whatever arrives and do not change.

## Re-evaluate when

P11 builds the real stage 3. Its fetcher needs the timer of point 4, and a test with a real socket for each phase:
connect, TLS, headers, body.
