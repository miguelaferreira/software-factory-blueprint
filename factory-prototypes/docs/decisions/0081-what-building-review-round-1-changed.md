# 0081 What building review round 1 changed in 0075 to 0080

Date: 2026-12-19
Capability: Red Zone confirmation flow (Z1), P18 review round 1
Amends: 0064 point 4 (what names a verified-prefix cache), 0075 (what a replay's list means, what names a cached
result), 0078 point 5 (two rows), 0080 points 4 and 7 (how this round's changes reach the real state); the review's
brief V7 ("ships in one release request")
Code: `prototypes/p18-confirmation-flow/src/p18/{replay,measure,m2,build,differ,writer,state,cli}.py`,
`host/p18/reseed-state.sh`, `prototypes/p14-gate-core/tests/test_gate_corpus.py`,
`prototypes/p18-confirmation-flow/tests/{controls,attacks}.py`

## Status

Adopted for P18. Written after the code, from what building and running it showed.

## Context

0075 to 0080 were pushed before the code of review round 1. Building and running it found two things those records did
not see, a third that 0064 left open, and a number of smaller ones. A committed record is never edited, so they are
collected here.

The first: 0066 has every verifier recompute a request's core and its text from the change and the base. Round 1 changed
how a request is computed and shown (0076's entries, 0079's signature rule, 0080's labels, diffs and grouping). A state
whose requests were built by the older code then no longer verifies, and a reader of a state that does not verify gets
no state at all (0064). The real state holds one such request, the confirmation of 0074.

The second: the first whole run of the suites after 0075 passed, and its replays were wrong. The replay of a change of
one comment line listed corpus case 10 as getting through. Three corpus tests failed in the replay's copy for reasons of
their own: one needed the key that signs run manifests, which the copy does not hold; two wrote a fixed value into a
policy file, and failed when the candidate had already changed that value. Before 0075 a replay ran in the checkout, with
the checkout's keys, and P18's corpus did not run on the candidate at all, so none of the three showed.

The third: on the real state `p18.cli status` still answered, while a walk from the seed refused the state. The reader's
cache of verified commits (0064 point 4) was named by the seed and the writer keys, and had been written by the older
code. A file on the operator's machine decided whether the state verified.

## Options considered

| Point | Options | Verdict |
|---|---|---|
| A state whose requests were computed by older code | Keep every older form of the computation in the verifier, and name the form in each request | Right for a factory whose history is worth keeping. It grows the core the hooks carry with every change to the differ or the text. Not built |
| | **A new seed by the operator** (0064 point 5, 0072 point 6), which names the tip it replaces | Chosen for the prototype: the history is one request |
| What names a verified-prefix cache | The seed and the writer keys (0064 point 4) | Verdicts of older code are taken by newer code: the state verifies with the file and not without it |
| | **The seed, the writer keys and a hash of the modules that verify** | Chosen |
| A corpus test that fails in a replay for a reason of its own | Tell such a failure from a case that gets through | Nothing in a test's result says why it failed |
| | **List every failed test as before; keep such reasons out of the corpus; measure that a change of no behaviour lists nothing** | Chosen |
| What names a cached replay result | The candidate's gate set and the runtime (0067, 0075) | A corrected corpus test would be answered with the result of the wrong one |
| | **The gate set, a hash of the corpus and the runtime** | Chosen |

## Decision

1. **A change to how a request is computed or shown ends the verifiable history of a state made before it.** That is
   what 0066 point 2 costs, and it was not said. Until the verifier carries more than one form of the computation, such
   a change reaches a state by a new seed, made by the operator by hand (`host/p18/reseed-state.sh`, `make p18-reseed`).
   The old state repository is moved aside and kept; the new seed names its tip. The script is written and not run here.
2. **Round 1 reaches the real state by that new seed, not by a release request.** The review's V7 and the README planned
   one release request for `request-list` and the SHA-256 change. There is no state in which to build it: under this
   code the history of the state seeded on 19 December does not verify. The new seed carries the tree of the checkout
   it is made in, the SHA-256 object format (0080 point 4) and the Red Zone list with 0074's 15 seconds.
3. **After a release that changes the verifier, the order is:** apply it (the old hook's last act, 0080 point 2),
   reinstall the hooks, and, if it changed how a request is computed or shown, seed anew. `host/README.md` has the
   table.
4. **A verified-prefix cache is named by the verifier's code too**: a hash of the modules beside `state.py`, which in a
   hook are the hook's copies. After any change to them a reader walks from the seed once. Whether a state verifies no
   longer depends on a cache file. `p18.cli` reports a state that does not verify in two lines: what the walk refused,
   and that this is either point 1 or a security event.
5. **A replay lists every corpus test that fails, whatever made it fail.** That errs towards showing more. It is stated
   in `replay.py` and in the README, because the request's line reads "case N is no longer stopped".
6. **A corpus test takes what it changes from the tree it runs on, and needs nothing in the factory folder that a
   replay's copy does not hold.** Fixed where found: P14's case 8 (raises the file limit the installed release has,
   whatever it is), P14's case 10 (makes the manifest key the way a first record makes it), P18's network-exception
   control (dates later than any entry the tree holds).
7. **A cached replay result is named by the candidate's gate set, a hash of every file beside the corpus tests, and the
   runtime.** The corpus is the checkout's and not part of a release (0075 point 7), so the gate set alone does not say
   which corpus answered.
8. **The measurement fails when a change of no behaviour lists a case.** M2's request "a comment in the runner" is a
   weakening by rule and changes what no gate does. `p18.measure` records what its replay lists and exits non-zero if
   that is not empty: such a case is the replay's own doing, and every other request's list holds it too.
9. **A replay's pytest inherits neither `FACTORY_RECORD` nor `PYTHONPATH`** and is run by the interpreter that runs
   the replay: it writes no measurement record and imports nothing from the checkout.
10. **A release holds bytes, not file modes.** The replay's copy keeps the mode a file has in the checkout. A candidate
    that only makes a file executable, or stops it being so, is no change to a release and is not seen by any check
    here. Not fixed.
11. **`shared/stub_agent/*.py` is part of `extra/`**: the cell image is built with it, and 0078 point 4 binds images
    through their recipes only if every input of a recipe is in the release.
12. **The cumulative diff of a release request carries no file diffs** (0080 point 8): the same lines are in the
    request's own diff, and twice 200 lines per file is not read.
13. **A file compared whole in which no line differs** (line endings, the end of the file) says so in one line in
    place of an empty diff.
14. **Corpus case 22 has two rows for 0078**, not one: the edited broker, and a control plane given no release check.
    Case 26's row `raise-ones-own-categories` runs with three operators, because with two it now meets
    `two-person-not-satisfiable` (0076 point 3) before the check it is there for.
15. **A push the state hook refuses keeps the hook's own lines** in the error the caller sees, so the refusal code is
    not cut off by a long git message.

## Consequences

- The real state does not verify under this code until the operator seeds anew. The confirmation of 0074 stays in the
  repository that is moved aside; its effect, 15 seconds, is in the new seed's Red Zone list by the operator's hand.
  Releases confirmed before a new seed are not rollback targets.
- In this prototype every change to the differ, its rules or the request's text costs a new seed. Before the first real
  use the verifier needs the first option above, or such changes need a path of their own.
- A change to any module of the verifier costs every reader and every hook one walk from the seed, which grows with the
  history (M4).
- A replay can still list a case that does not get through, for a candidate that changes a value some other corpus test
  assumes. The operator then sees more than is true, never less. Point 8 catches the kind that every replay would list;
  it cannot catch the kind that one candidate brings out.
- The records of the run at `81347c0` are kept. Its M3 record lists the false cases (10 for every request, 8 and one
  control for two of them); the README says so beside the corrected figures.
- A change to any corpus test, or to a helper beside one, empties the replay cache.

## Re-evaluate when

The verifier carries versions of the request computation (points 1 to 3 then go); a release tree records file modes
(point 10); a replay first lists a case that the operator finds is not true.
