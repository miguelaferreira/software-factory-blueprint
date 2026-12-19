# 0080 Review round 1: exception dates, hooks that check their own code, and a request an operator can read

Date: 2026-12-19
Capability: Red Zone confirmation flow (Z1), P18 review round 1, findings V6, V7 and V8
Amends: 0057 (the form of an exception's date), 0067 point 3 (how the date is compared), 0064 point 3 (what a hook
checks), 0066 (what a request shows), 0068 point 1 (how a weakening is acknowledged), 0074's finding on the missing
command
Code (planned): `prototypes/p14-gate-core/src/p14/{g2,gitutil}.py`, `prototypes/p18-confirmation-flow/src/p18/{differ,
request,confirm,cli,gitread,state,m1,m2}.py`, `adapters/{state,remote}/local_bare/*.py`, `host/p18/`

## Status

Adopted for P18. Written before the code.

## Context

The review found a way to show an exception's later date as a strengthening, four smaller defects, and asked for the
request to be made readable from what M2 showed.

- **Dates.** The differ compares `expires` as text. G2 reads it with `date.fromisoformat`, which also takes `20261220`
  and `2026-W52-7`. From a base that says `20261220`, a change to `2026-12-31` is shown as stronger while G2 excuses the
  test for eleven more days.
- **Hooks.** `protect` copies the verifier beside each hook once. A release that changes the verifier leaves the old
  copy running, and nothing says so.
- **Object format.** The zero id is written as forty zeros in three places. A SHA-256 state repository has sixty-four.
- **Paths.** A path that is not UTF-8 makes a reader raise instead of reporting that the state does not verify.
- **The code.** The prompt for a weakening prints the code it asks the operator to type.
- **The command.** `p18.cli` cannot propose a list change (0074).
- **Reading.** M2: replay cases printed once per runtime, a changed code file shown as two hashes, a weakening with no
  corpus case opening with "every corpus case is still stopped", labels like `(stronger) ... [removed; more-is-weaker]`,
  and a yes/no question that measured nothing.

## Options considered

| Question | Chosen | Not chosen, and why |
|---|---|---|
| The date's form | Only `YYYY-MM-DD`, in G2 and in the differ; any other form makes the list invalid for G2 and is a weakening in the differ | Normalising other forms: two readers would have to normalise the same way for ever |
| A stale hook | Each hook hashes its own files and refuses when they are not the active release's | Updating hooks silently at apply: on a real host Z1 does not hold that credential (0064) |
| How a weakening is acknowledged | The operator types the number of weakenings the request lists | Typing a code the prompt prints proves nothing; typing the code from the header is copying, though from further up |
| A changed code file | A unified diff in the request, cleaned and cut at 200 lines | Two hashes; or the whole file |
| The state repository's object format | New state repositories are SHA-256; the zero id is read from the repository | Converting a seeded repository in place: git cannot |

## Decision

1. **`expires` is `YYYY-MM-DD` and nothing else.** G2's exception check matches the form before it parses; another form
   makes the exceptions list invalid. The differ compares two such dates as dates; a value in any other form, old or
   new, is a weakening. Corpus case 25 gets a row.
2. **A hook refuses when its own code is not the active release's.** The state hook and the remote's hook hash the
   modules beside them and compare them with the active release's `runner/` copies. A new operator step reinstalls
   both hooks from the active release, to be run after a release that changes them is applied. The apply that changes
   them is accepted by the old hook: it is the last thing the old hook does.
3. **The zero id comes from the repository's object format**, in `gitread.py`, both hooks and `p14/gitutil.py`.
4. **New state repositories use SHA-256.** The local bare adapter creates them so. The real state seeded on 19 December
   stays SHA-1 until the operator seeds a new one that supersedes it (0064's key-loss path); that is the operator's
   step and is not run here.
5. **A path that is not UTF-8 is a `GitReadError`**, so a reader reports a state that does not verify.
6. **The prompt for a weakening does not print the code.** It asks for the number of weakenings listed in the request.
   An emergency that weakens nothing asks for the word `emergency`.
7. **`p18.cli request-list --kind operators|red-zones <file>`** proposes a list change.
8. **The request as shown** (0066's rendering, which every verifier recomputes):
   - replay cases are shown once, grouped by corpus case, and a runtime is named only where the runtimes disagree;
   - a weakening with no corpus case opens with "No corpus case covers this weakening. What it changes:" and the
     differ's lines;
   - a text file compared whole carries a unified diff in its entry, each line cleaned as the rationale is, cut at 200
     lines and marked when cut; a file that is not text keeps its hashes;
   - each change is labelled by what it does: "removed (stronger)", "raised (weaker)".
9. **M2 is run again, short** (operator step): five requests, at least two weakenings the operator is willing to sign,
   and the question "name one thing this change would let through, or say none". M1's step for a process outside the
   GUI session is run again too.

## Consequences

- An exceptions list with a date in another form stops G2 for that repository until it is fixed.
- After a release that changes the verifier or a hook, every push is refused until the operator reinstalls the hooks.
  That is loud on purpose.
- Requests grow: a diff of up to 200 lines per changed code file is part of the request's bytes and of what is signed.
- The number of weakenings is short to type and can be guessed by a careless operator. It does require reading the
  line that states it.

## Re-evaluate when

- The short M2 shows the answers cannot be checked against the request, or that the diff is not read.
- The real state is seeded again: 0074's and this record's notes on SHA-1 then close.
