# 0091 A request is recomputed from the change and the base; one byte encoding verifies

Date: 2026-12-18
Capability: Red Zone confirmation request (Z1), P18 step 3
Code (planned): `prototypes/p18-confirmation-flow/src/p18/{canonical,sanitize,release,request}.py`
Relates to: 0027 (the patch hash, which canonicalises nothing), 0089 (where requests live)

## Status

Adopted for P18. Written before the code.

## Context

The operator signs a hash. T11 and T12 are both about the distance between that hash and what the operator read: a
summary that hides the change, an edit after signing, two files that parse to the same request. The gates doc lists the
fields and says Z1 builds every one deterministically, with the proposer's rationale shown last as untrusted.

## Options considered

| Question | Options | Verdict |
|---|---|---|
| What is hashed | The file's bytes as stored | Two byte strings that parse alike both verify unless something else forbids it |
| | A canonical re-encoding of the parsed JSON | Hides a difference in the stored bytes from the hash |
| | **The canonical bytes, and the stored file must be exactly those bytes** | Chosen: one encoding, and the hash is over what any viewer shows |
| Who supplies fields | The proposer sends a request file | Corpus case 30. Refused: Z1 takes a change and a rationale, nothing else |
| | **Z1 computes the core from the two trees; the verifier recomputes it** | Chosen |
| Proposer text | Rendered as Markdown | HTML comments and markup hide text in a git viewer |
| | **Plain text, pure ASCII, every other character shown as an escape** | Chosen |

## Decision

1. **Kinds:** `gate-store` (only files under `store/` of the release tree differ: `policy.json`, `repositories.json`,
   tool configurations and locks, `network-exceptions.json`), `release` (anything else in the tree differs: runner,
   adapters, hook, harnesses, image recipes, locks and digests, host tools), `operator-list`, `red-zone-list`,
   `revocation`. The kind is computed from the paths that differ, never taken from the proposer.
2. **Three parts.**
   - **Core**, a pure function of the base's control state and the change: kind, `base` (0089 point 6), `change` (the hash
     of the candidate tree or file), Red Zone categories by path, the semantic diff, the weakening flags, the
     cumulative diff (0092), the candidate's gate-set version, the required signatures and the reason for that number
     (0096). The verifier recomputes the core from the state repository alone and compares.
   - **Evidence**, what Z1 measured: the corpus replay per runtime (0092), the factory test suite's result, each with the
     gate-set version it was made for. The verifier checks its shape and that it is for this candidate; it cannot
     rerun it. Evidence is consistency (0094 says what that leaves open).
   - **Envelope:** created, expires (created plus `expiry_days` from the Red Zone list; 7 is a guess), mode (`normal` or
     `emergency`), and the rationale: untrusted, sanitised, capped at 2000 characters (a guess), with the SHA-256 and
     length of what the proposer sent.
3. **Canonical encoding.** UTF-8 JSON with sorted keys, separators `,` and `:`, ASCII only (`\uXXXX` for the rest), no
   floats, no duplicate keys, one trailing newline. The request hash is SHA-256 over those bytes. A stored
   `request.json` verifies only if its bytes equal the canonical encoding of what it parses to, with a parser that
   refuses duplicate keys, floats and non-finite numbers. So a second encoding of the same request (other key order,
   white space, an escaped letter, a duplicate key) does not verify, and the path `requests/<hash>/` must match.
4. **The signed message** is a short fixed text, signed in namespace `factory-confirmation` (0090): version, mode,
   request hash, change hash, base, expiry and operator id, one per line. Everything the operator approves is reachable
   from the request hash; the other fields are there so a signature read alone says what it is.
5. **The short code.** Eight characters from the request hash (base32 without look-alike letters), shown on the first
   line of `request.txt`, by the `confirm` command and in the confirmation record. It lets the operator compare what
   two devices show (0093).
6. **`request.txt`** is rendered from `request.json` by a pure function, and the verifier checks it is that
   rendering. Order: short code and kind; weakening flags, each with the corpus cases that would now merge, in words, or
   "no corpus case covers this" with the consequence shown another way; required signatures and why; expiry; the
   semantic diff; the cumulative diff; the test suite result; the rendered diff; and last, under a marked line, the
   rationale, every line prefixed so it cannot pass for a heading.
7. **Sanitising applies to every byte that came from a change or a proposer**, not only to the rationale: a
   network exception's `reason` field is proposer text too. The renderer emits printable ASCII and newlines only.
   Control characters, ANSI escapes, bidirectional and zero-width characters, and all other non-ASCII are shown as
   visible `\u{...}` escapes; `<!--` and `-->` are broken up; overlong lines are wrapped. A request whose rationale
   needed escaping says so in a flag, so hidden text becomes a visible fact about the request.

## Consequences

- An edit to any field after signing, the rationale included, changes the request hash and voids the signature.
- A request cannot be rebuilt to the same hash later: `created` differs. A rejected or expired request is gone, and a
  new one must be read again.
- The rendering is ugly for honest non-ASCII text (a name with an accent shows as an escape). That is the price of one
  rule with no exceptions.

## Re-evaluate when

A viewer other than a terminal and a git client is adopted (then its own hiding places must be listed); requests carry
evidence a verifier can recheck (a remote referee, L2).
