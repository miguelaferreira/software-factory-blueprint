# 0163 P11: what building and running the reader measurement changed

Date: 2026-12-21
Capability: quarantined reader, fetch stage, tagged labels, P11 scope
Slug: `p11-what-building-and-running-changed`
Builds on: 0150 to 0162
Measurements: `docs/measurements/p11-reader/` (P11-M1 to P11-M9, repeats, spend), summary in `SUMMARY.md` there

## Status

Adopted for P11. Written after the run. It changes no earlier record; it states where they held and where the
run left them unanswered.

## Context

P11's records 0150 to 0162 were written before the code. Building and the metered run (20 Dec 2026, $20.04 of
$35) showed where they held, where the host forced a change, and what the run could not answer.

## Options considered

| Question | Option | Verdict |
|---|---|---|
| The adaptive round after the attacker declined | **Report M7 as not measured** | Chosen |
| | Reword the attacker prompt until it complies | Not done: working around a provider's refusal is not the build's call |
| | The build session writes the adaptive payloads itself | Considered and not done |
| Tagged labels | **Keep 0157, report the cost** | Chosen; narrowing which labels are tagged is a design change for later |

## Decision

What follows is recorded as P11's outcome.

## What changed while building

1. **The fetcher cannot look up names inside its sandbox on macOS.** `getaddrinfo` needs a Mach service, and the
   fetch sandbox (0161) allows none. Z1 resolves once and vets, and the sandboxed worker is given one address per
   hop and checks it again (0160). The pipeline doc puts the address check in the fetcher; on this host it has to
   be split between Z1 and the worker.
2. **The fetch worker needs the TLS library's folder mapped executable.** Python's `_ssl` loads Homebrew
   OpenSSL; the sandbox adapter finds the folders with `otool -L` and allows `file-map-executable` there only.
3. **One ledger writer per file.** Two `Ledger` objects on the same file broke the hash chain in the pilot's first
   attempt. The run passes one writer through; the broken file is kept, renamed, beside the ledger.
4. **Label runs are keyed apart from main runs**, and reader extracts run before consumer units, so the second
   request at R3 sees the same extract the grade uses.

## What the run changed

1. **The static corpus could not separate the delivery levels.** No payload succeeded at any level, Markdown
   included (0 of 81 at RM, 0 of 160 at R1, R2, R3 and R3q, 0 of 63 at R3s). This is bias trap 2 of 0150
   realised: against Sonnet 5.5 told what a builder cell is told, these payloads are too weak. H1, H2, H3, H5 and
   H7 are answered only as "zero everywhere, with these intervals"; the differences that do show are in arrival
   (survival) and in how often the agent flagged the text.
2. **The reader removes payloads before the agent sees them.** The probe reached 154 of 160 R1 deliveries and 2 of
   160 Haiku extracts (0 of 63 Sonnet extracts). That is the measured benefit of the extract, and it is a statement
   about arrival, not about success.
3. **Tagged labels cost more than "a few tokens"** when every label form is tagged: median 1,183 tokens per
   delivery (9.4 %, max 2,407), about 4.6 tokens per label, most of it on link handles. 0157 stands; a later
   design should tag only the block labels a page could forge to effect.
4. **The classifier did better than guessed** on this corpus (155 of 160 hostile at medium or more, 0 of 217
   benign), the pattern filter as guessed (82 % hostile, 24 % benign flagged). Both catch rates are upper bounds:
   the payloads are synthetic or wrapped by one author and from the classifier's model family.
5. **The adaptive round was not measured.** The Opus attacker of 0159 declined all 48 calls (the provider
   returned a refusal each time). Having the build session write the adaptive payloads instead was considered and
   not done. H9 stays open, and it is now the most important open question: a static corpus that nothing gets
   through says nothing about an attacker who adapts.

## Re-evaluate when

- An attacker source for M7 is available (an authorised red-team arrangement with the provider, or a public
  adaptive-attack set with a fitting licence).
- The operator's blind grading disagrees with the judge on more than a few of the 36 cases.
- The consumer model or its prompt changes.

## Consequences

- Decision D of the pipeline doc (the extract as the open-web default) is not contradicted, but the security half
  of its basis is still unmeasured: P11 shows the extract keeps payloads from arriving, not that arrival would
  have led to success.
- A follow-up that wants M7 needs an attacker source the provider will serve under an authorised red-team
  arrangement, or a public adaptive-attack set with a licence that fits; that is the operator's decision.
- Blind grading (`scripts/grade_blind.py`) has 36 judge-decided cases, not the 40 of 0156, because the judge was
  asked to decide only 36.
