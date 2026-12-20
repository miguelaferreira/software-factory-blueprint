# 0077 P10 parser sandbox: deny by default, nine named allowances

Date: 2026-12-19
Capability: sandbox for parsers of hostile bytes (Z3), macOS
Slug: `p10-deny-by-default-parser-sandbox`
Supersedes: `p10-transform-sandbox-sandbox-exec` on the profile (point 1) and the self-test (point 5), and
`p10-what-building-changed` point 6. Review round 1, findings S1 and S2, brief K1.
Code (planned): `adapters/parser_sandbox/macos_sandbox_exec/adapter.py`, `shared/transform/probe.py`, `shared/transform/worker.py`

## Status

Adopted for P10. Written after probing on macOS 27.2.1 (19 Dec 2026) and before the adapter is changed.

## Context

The first profile allowed everything and denied the network, writes, reads under `/Users` and `/Volumes`, and other
programs. The review names two holes, and both are real on this machine:

- **Mach services (S1).** Outside any sandbox, a lookup of `com.apple.coreservices.launchservicesd`,
  `com.apple.pasteboard.1` and `com.apple.nsurlsessiond` succeeds. The first profile did not deny Mach lookups, so
  a compromised parser could ask those daemons to open a URL, fetch one, or read the clipboard, with
  `(deny network*)` passing its probe.
- **Reads (S2).** `/private/var/folders`, `/private/tmp`, `/Library`, `/opt/homebrew` and `/etc` stayed readable,
  and file metadata under `/Users` was readable. A parser's output goes to a model provider, so what it can read
  it can send.

What the worker needs was measured, not guessed: a deny-by-default profile was run on a synthetic page for the
stdlib transform, the dump, `trafilatura` (which loads `lxml`) and `markdownify`, with the system's sandbox denial
log (`log stream --predicate 'sender == "Sandbox"'`) read after each run, and each allowance was then removed in
turn while the four outputs were compared by hash.

## Options considered

| Option | Stops S1 and S2 | Works here | Verdict |
|---|---|---|---|
| **Deny by default; allow only what removal-testing shows the worker needs** | Yes | Yes: nine entries, none of them a Mach service | Chosen |
| Deny by default and import the system's `system.sb` or `bsd.sb` | Partly | Yes | Rejected: those allow about twenty Mach services (preferences, logging, directory services, `trustd`, which fetches from the network for its callers), all file metadata, and every XPC service for a version 1 profile |
| Keep allow-by-default and add `(deny mach-lookup)`, wider read denials, and IPC and IOKit denials | Yes, for what is listed | Yes | Rejected: every class of operation not thought of stays allowed |
| A cell | Yes | Not allowed in P10 | Out |

## Decision

1. **Profile.** `(version 1)`, `(deny default)`, then exactly these:

   | # | Allowance | Why the worker needs it (what fails without it) |
   |---|---|---|
   | 1 | `process-exec*` under the interpreter's install folder | The framework build of Python re-executes its own binary. Without it nothing starts |
   | 2 | `file-read*` and `file-map-executable` under the interpreter's install folder | The standard library and the interpreter's own libraries |
   | 3 | `file-read*` and `file-map-executable` under the virtual environment | `pyvenv.cfg` and, for the third-party jobs, `lxml`'s compiled modules and the packages |
   | 4 | `file-read*` under `adapters/` and `shared/transform/` | The worker and the transforms |
   | 5 | `file-read-data` on the two import roots, as literals | Python lists a folder on its path before importing from it. The folders' entries are listed; nothing else in them is readable |
   | 6 | `file-read*` on the one input, as a literal (two for the yardstick job) | The page |
   | 7 | `file-read*` on `/`, as a literal | The dynamic loader aborts without it |
   | 8 | `file-read-metadata` on each ancestor folder of 1 to 6 and of the output folder, and on each symbolic link on the way to the interpreter, as literals | Path resolution. A folder's own metadata only: no file in it can be read, listed or tested for existence |
   | 9 | `file-write*` under the output folder | The result |

   Removal-testing showed these are **not** needed and they are not allowed: the system's loader-support profile,
   an explicit system-call allowance, reads of `/usr/lib` and `/System/Library` (the system libraries come from the
   shared cache the kernel maps), `/dev/urandom`, `/dev/null`, process information, signals, any Mach lookup, any
   IPC, any IOKit, and kernel settings (next point).
2. **No kernel settings.** `trafilatura`'s imports call `os.uname()`, which reads five kernel settings including
   the host name. Rather than allow the machine's name to a parser, the worker replaces `os.uname` with fixed
   values before importing any transform. `sysctl-read` stays denied.
3. **The interpreter runs with `-I -B`**: isolated as before, and it does not try to write bytecode next to the
   code it may only read.
4. **Self-test, extended.** Under the profile every one of these must be denied, and outside it the control must
   show each one allowed: a TCP connect to a loopback listener; Mach lookups of
   `com.apple.coreservices.launchservicesd`, `com.apple.pasteboard.1` and `com.apple.nsurlsessiond`; reading a
   canary under the state folder, one under `$TMPDIR` and one in `/private/tmp`; `stat` of the state-folder canary
   by name; reading the host name; listing the home folder; writing outside the output folder; starting
   `/bin/echo`. Writing inside the output folder must succeed in both. Anything else stops the batch.
5. **Same outputs.** Every corpus job is run again under the new profile and each output's hash compared with the
   stored one. A difference is explained or it is a defect. M6 reports the CPU change.
6. **In every record.** The profile's text with paths replaced by their roles is hashed, and the hash goes into the
   conditions of every record whose numbers came through the sandbox (`p10-fetch-deadline-and-conditions`).

## Consequences

- The profile names paths of this machine's Python install. A different install layout (a `uv`-managed Python
  under the home folder, say) is covered by the same nine rules, since they are built from the running
  interpreter's own paths; the self-test says at once if they are not enough.
- A macOS update can change what the loader needs. Then nothing starts, which is the safe way to fail.
- The fixed `os.uname` could change what a third-party library does. Point 5 checks that it does not change output.
- Still not a cell: system calls are not filtered, and the kernel's sandbox is the only boundary.

## Re-evaluate when

The self-test or the same-output check fails after an OS or Python update; P11 reuses this sandbox for a parser
with other needs (each new allowance gets the same removal test and a line in a record).
