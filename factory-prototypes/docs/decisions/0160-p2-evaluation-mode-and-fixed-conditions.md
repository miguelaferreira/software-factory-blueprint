# 0160 P2: evaluation mode, fixed conditions and the money cap

Date: 2026-12-22
Capability: first end-to-end run, scope
Slug: `p2-evaluation-mode-and-fixed-conditions`
Builds on: 0005, 0018 (host ports), 0110 (work state), 0132 (a gateway session of its own)

## Status

Adopted for P2. Written before the code.

## Context

P2 answers two questions and keeps them apart: do the parts work together on real tasks, and what does an accepted
change cost? Both need every condition that moves a cost to stand still, and neither may touch a real product.

## Options considered

| Question | Option | Verdict |
|---|---|---|
| Where work is merged | **A local bare repository as the protected remote, a local bare work state** | Chosen: nothing P2 does can reach a product or the shared state |
| | A scratch repository on the git host | Costs workflow runs and proves nothing P20 has not |
| Host ports | A gateway port of P2's own | Not possible without the operator: the host firewall lets a cell reach only the ports in `host_network.json` |
| | **The factory's ports, taken only when free** | Chosen. `p2-pilot` and `p2-run` refuse to start while another process holds them |
| Models | Sonnet 5.6 and Opus 5.6 | Same prices; every earlier measurement used 5.5 |
| | **Sonnet 5.5 as T2, Opus 5.5 as T3** | Chosen |
| Effort | Leave it to the API's defaults | They differ: high for Sonnet 5.5, medium for Opus 5.5. The comparison would measure effort |
| | **Medium, set on the command line for both** | Chosen; the pilot reads it back from the recorded requests |

## Decision

1. **Evaluation mode.** Everything is local, below `.factory/p2/`. P2 claims no real task and pushes to no other place.
2. **Fixed conditions**, written into every measurement record: the two models and their prices on the day; effort
   medium; Claude Code 2.1.346; one harness; one task-set version (a hash over specs, plans and references); the gate
   set; the two repository hashes; the runtime. All are frozen after the pilot.
3. **Own session, ledger and cap, shared ports.** P2 has its own gateway session, ledger and cap of $75 ($6 for the
   pilot). It does not have its own port, so a P2 run and another prototype's cells take turns.
4. **The cap holds in the worst case.** The session refuses a call when what is spent, plus every open call at its
   largest possible price, plus this one, would pass the cap (0168).
5. **The projection decides.** The full run is priced from the pilot's ledger. At or under $75 it goes on; above, it
   stops with the projection and the cuts in the brief's order: retry pairs to 4; T3 on test-writer and
   characterisation tasks; T3 to two runs. T2's runs and part B are never cut.
6. **Integration failures are results.** Each is written down with its cause and the owner of the part before it is fixed.

## Consequences

- A P2 run and P12's cells cannot overlap. The run is long and unattended, so it is started when nothing else needs cells.
- Costs hold for these models, this effort and this agent version only.

## Re-evaluate when

- The pinned agent accepts the 5.6 models and someone needs their numbers: a run of its own, not a mix.
- The firewall learns a second set of ports, which a factory with two gateways would need.
