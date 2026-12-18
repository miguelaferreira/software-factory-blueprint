# 0067 P10 transform sandbox: `sandbox-exec` with three denials and a watchdog

Date: 2026-12-18
Capability: sandbox for parsers of hostile bytes (Z3), P10 scope, macOS only
Slug: `p10-transform-sandbox-sandbox-exec`
Builds on: 0001 and 0010 (the sandbox runtimes P10 is told not to start)
Code (planned): `adapters/parser_sandbox/interface.py`, `adapters/parser_sandbox/macos_sandbox_exec/`,
`shared/transform/worker.py`, `shared/transform/probe.py`

## Status

Adopted for P10 on macOS. Not a replacement for the Z3 sandbox runtime.

## Context

The transform parses hostile HTML with a third-party C library (`lxml`) among others. The design runs every parser
in a network-less sandbox with memory and time limits. P10 may not start Apple container or Podman, and must not
parse hostile bytes in an unconfined process either.

What a compromised parser could do on the operator's machine, and what P10 has to stop:

1. Send data out: needs the network.
2. Change the machine or the repository: needs writes outside its output.
3. Read the operator's files (keys, the ledger, other pages) and copy them into its **output**, which later steps
   send to a model provider. Network and write denials do not stop this; a read denial does.
4. Start other programs.
5. Use all the CPU or memory.

Probe on this machine (macOS 27.2.1, Apple silicon, 18 Dec 2026), a script run under the profile below: write to the
output folder allowed; write elsewhere, list the home folder, read `~/.ssh`, TCP connect, DNS lookup, bind a local
port and start `/bin/echo` all denied. `setrlimit(RLIMIT_AS)` fails on macOS ("current limit exceeds maximum
limit"), so an address-space limit is not available.

## Options considered

| Option | Stops 1 to 4 | Runs here without a container or `sudo` | Verdict |
|---|---|---|---|
| **`sandbox-exec` with allow-by-default and explicit denials for network, writes, reads under `/Users` and `/Volumes`, and process execution** | Yes (probed) | Yes | Chosen |
| `sandbox-exec` with deny-by-default | Yes, more strictly | Yes, but the list of what the Python runtime and `lxml` need is long, undocumented and changes between macOS releases | Not for P10: a profile that breaks on an OS update fails closed, which is right, but P10 would spend its time on the profile. The stricter profile is the next step if this tool is kept |
| A container or VM cell | Yes | Not allowed in P10 | Out, by the brief |
| A separate macOS user | 2 and 3 only | Needs `sudo` to create | Rejected |
| App Sandbox entitlements | Yes | Needs a signed app bundle | Rejected |
| `ulimit` only, no sandbox | Only 5 | Yes | Rejected: the brief forbids dropping the sandbox |

## Decision

1. **Profile**, generated per run with absolute paths:

   ```
   (version 1)
   (allow default)
   (deny network*)
   (deny file-write*)
   (allow file-write* (subpath "<output folder>") (literal "/dev/null"))
   (deny file-read* (subpath "/Users") (subpath "/Volumes"))
   (allow file-read* (subpath "<worker code>") (subpath "<virtualenv>") (subpath "<interpreter home>")
                     (literal "<the one input object>"))
   (deny process-exec*)
   (allow process-exec* (subpath "<interpreter home>"))
   ```

2. **One process per (page, transform).** The worker reads one input object, writes `text` and `meta.json` to an
   empty output folder made for it, and exits. The interpreter starts with `-I` (isolated: no user site, no
   `PYTHON*` variables, the script's folder not on the path) and an environment of `PATH` and `LANG` only.
3. **Limits.** CPU: `RLIMIT_CPU` of 20 seconds, set before the worker starts. Wall clock: 30 seconds, then kill.
   Memory: the parent reads the worker's resident size every 100 ms (`ps -o rss=`) and kills it above 1 GB; the
   peak from `wait4` goes in the record. Open files: `RLIMIT_NOFILE` 64. Output: `text` above 10 MB is refused.
   Input: at most the fetcher's 5 MB.
4. **The parent trusts nothing it reads back.** `meta.json` is parsed with a size cap and checked against a schema
   of counts and short strings; `text` is treated as untrusted content from then on.
5. **Self-test before every batch** (`shared/transform/probe.py` under the same profile): a TCP connect to a
   listener the parent opened on loopback, a write outside the output folder, a read of a canary file the parent
   put under the state folder, and starting `/bin/echo` must all fail, and a write inside the output folder must
   succeed. The parent also runs the connect without the sandbox as the positive control. If the self-test does not
   come out exactly so, or `sandbox-exec` is missing or returns an error, the batch stops with a message. Nothing
   is transformed without the sandbox, and there is no flag to skip it.
6. **Measurements (M6):** user plus system CPU time and peak resident size per page per transform from `wait4`,
   with the cost of an empty worker (interpreter start, imports) reported beside it.

## Consequences

- `sandbox-exec` has been marked deprecated in its manual page for years and still works on macOS 27.2.1. Apple
  may remove it. Point 5 turns that into a stop, not a silent downgrade.
- The profile is not deny-by-default: the worker can still read system files and anything outside `/Users` and
  `/Volumes`, and can use Mach services the profile does not name. It is a seat belt for a one-off measurement over
  an approved list, not the design's Z3 sandbox.
- The memory limit is enforced by polling, so a worker can exceed it for up to 100 ms.
- Linux has no equivalent here; a Linux run of P10 needs the Z3 runtime or a new adapter (bubblewrap, a record).
- Exit path: the interface is `ParserSandbox.run(worker, input, output, limits) -> Outcome`; a cell-based adapter
  replaces this one when containers are allowed.

## Re-evaluate when

`sandbox-exec` fails the self-test on a macOS update; the transform runs on demand rather than over an approved
list; P11 builds the reader stage and needs the same sandbox for more than HTML.
