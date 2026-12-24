# 0172 P2: what building changed, before any paid run

Date: 2026-12-22
Capability: gates, gateway, scheduler, agent cell
Slug: `p2-what-building-changed`
Builds on: 0046, 0047, 0160 to 0171

## Status

Adopted for P2. Written after the free checks and before the pilot.

## Context

Records 0160 to 0171 were written before the code. Building it and walking twenty reference changes through real gates showed where they
were incomplete. Nothing here reverses them.

## Options considered

| Question | Option | Verdict |
|---|---|---|
| A long expected value in a Python test | Leave strings joined side by side out of the places to change (0047) | An honest test was refused: the formatter's 100 columns force the join, and G2 and G3 then find no place to change |
| | **Count them as one place, and change one piece** | Chosen. Joins with an f-string, bytes or a comment between them stay out |
| What the agent can check itself | Nothing: it learns from a rejection | Pays for a try to learn a line length |
| | **The gate's own lint and type configuration, read-only, and one script** | Chosen: the configuration is no secret |
| Part A's bases | Apply the references as patches | A base no gate has seen |
| | **Merge them through the gates once per session** | Chosen: also repeats free check 1 before every paid run |
| A run that stopped | Start again | Pays twice |
| | **Go on from the rows on disk** | Chosen: part B's merges are made again from their patches, through the gates |

## Decision

1. **G1 (0162).** Line numbers inside a message ("defined on line 12") are replaced before findings are compared. An exit code above 1 is a
   failure of the tool, never a finding. That output past the bound is refused is a unit test, not a corpus case.
2. **G3 (0163, 0164).** A mutation run in which no mutant was judged at all is a finding of its own, `no-mutant-judged`. A target test without
   a place to change is now refused in the test-writer task, where it can be repaired, and not in the build task after it (case 69).
3. **Python sites.** Plain strings joined side by side are one site; the first piece that is not empty is changed. No line moves.
4. **Two gate runs at once** share one environment build and one run of the base: each is made once, under a lock.
5. **Prices.** An entry cached for an hour costs twice the input price, not 1.25 times. The gateway reads which kind it was from the usage.
   A cell's own hold counts the bytes of its last request as cached. Priced as new input, as 0168 has it, a try with 150,000 tokens of context
   is refused with a quarter of its budget left. The session's hold still prices every byte as new, so the $75 holds in the worst case.
6. **The agent's cell** gets two read-only folders beside the test environment: the gate store's `tools/` and one script that runs the same linter,
   formatter and type checker. The rest of the gate store is not there.
7. **Scheduler.** Two events, `try-cut` and `spec-gap`, and one action, `park`. Without a router the scheduler does what it did.
8. **A cell that has ended counts as running** until the scheduler has been told. Otherwise a run can end between a cell and its gates.
9. **A cut try** passes on its unfinished change and the word for why it was cut. A try in which no model call was answered is not a try.
10. **Approvals** are checked against the key the operator names again at each paid step, not against a file in the same folder.
11. **The cap** counts all of P2's paid sessions together, from their ledgers.
12. **The projection** assumes that at least 35 % of first tries fail, whatever four pilot tries say.
13. **An answer that breaks off is charged**: what the provider had said by then, with at least 4,000 tokens of output, and the request as new
    input if it had said nothing. Until now such a call cost nothing in the ledger, on every prototype.
14. **How a try ends** has two families. `accepted`, `merged`, `rejected`, `cut` and `gap` are the agent's. `not-started`, `interrupted` and
    `not-judged` are Z1's: they are in the spend and in no rate. The first two are done again when a run goes on; in part A the third is not,
    because it was paid for. A gate runner that fails is run once more on the same change.
15. **A call may write at most 32,000 tokens**, on both models, said to the agent. By itself it asks for 128,000. The session sets a call's
    whole limit aside, so two open calls on Opus 5.5 would have ended the $6 pilot after about $0.90. Found by running the real agent against
    a provider that is a fake. For the same reason the pilot runs one cell at a time.
16. **PyYAML** is in Markdown's test environment: its own tests need it.

## Consequences

- Two of the design's rules were in conflict, and only a real repository showed it: a line length that forces a join, and a site rule
  that refuses joins.
- A new test that calls untyped code of the repository fails strict typing (`no-untyped-call`). G1 against the base does not excuse it, since
  the finding is new. On an untyped code base an agent has to work around it, and M2 counts how often it does not.
- The conditions of a recording include the tools' configuration, because the agent could read it.

## Re-evaluate when

- The pilot shows the agent cannot use the check script, or a try is cut for turns or time.
