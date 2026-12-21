# 0113 A notification carries a code and a command; the operator starts the prompt, and touches only after typing the code

Date: 2026-12-20
Capability: asking and telling operators (Z1), P20 step 4
Code (planned): `prototypes/p20-scheduler/src/p20/{notify,cli}.py`, `adapters/notifier/interface.py`,
`adapters/notifier/macos_notification/adapter.py`, `adapters/notifier/work_inbox/adapter.py`
Relates to: 0093 (signatures an operator did not mean), P18's M1 and M2 (the prompt names `ctkcardtoken`, not the
request; a background job can raise it), 0105 point 6, 0110 (the inbox)

## Status

Adopted for P20. Written before the code. Two channels and no more: channels are not compared (Miguel, 20 Dec).

## Context

Nothing tells an operator that a request waits. Whatever does becomes a way to reach the operator, so it must carry
nothing an attacker can use: the request's rationale is the proposer's text, and a link or a button that signs would
let a notification stand in for the operator's decision. P18 found that the Touch ID prompt does not say what is being
signed and that a process the operator did not start can raise it.

## Options considered

| Option | Verdict |
|---|---|
| A notification with the request's summary and an action button | Proposer text on the lock screen; a button is a way to act without reading |
| A notification that opens the request in a viewer | "A file to open" is the thing to avoid |
| **A notification with four fields from a fixed vocabulary, and a command the operator types** | Chosen |
| Email or chat through a third-party service | Another credential and another reader of factory state; out of scope |

## Decision

1. **A notification is four fields**: the request's id (the first 16 characters of its hash), its kind (from the fixed
   list of request and notice kinds), the short code P18 derives from the hash, and the command to run. The text is
   built from a template by `notify.py`; no field is free text, and the notifier refuses a value outside its pattern.
2. **Two channels**, each an adapter:
   - `macos_notification`: an OS notification from the scheduler, through the system's own scripting tool
     (`osascript`); no third-party install;
   - `work_inbox`: an entry in the work state (`inbox/<operator>/<request>/<n>.json`, 0110), which a second factory
     sees when it fetches, and which `factory inbox` lists.
3. **Who is told.** For a request: every listed operator who can give one of the signatures it still needs, in one
   commit. A scheduler that finds a waiting request whose inbox lacks a needed operator adds the entry. For a notice
   (pause limit passed, a release refused, a tampered result, a policy event): the machine's own operator.
4. **Reminders** follow `policy.reminders_s` (a guess: 4 hours, then every 24 hours) from the time of the first
   entry, until the request is signed by that operator, rejected, expired or lapsed. They are computed from the
   records, so a machine that slept sends at most one for the gap. A remote routine writes them when no machine is
   awake (0115).
5. **The prompt order.** The operator starts `factory confirm <code>` themselves. The command then: syncs (0114);
   prints the request as P18 renders it; asks the operator to type the request's short code (for a weakening, also
   the number of weakenings, as 0105 has it); prints "one touch"; asks the key once. The key is asked only after the
   typed code matched, and never by the scheduler.
6. **What an operator is taught** (printed by `factory inbox` and in the operator script): touch only after typing a
   code you can see; a prompt at any other moment is a security event.
7. **A notification never starts anything.** Neither adapter registers an action, a URL or a reply.

## Consequences

- This narrows P18's gap and does not close it. A process with the operator's rights can still raise the prompt, and
  it can time it to the moment after the operator typed a code, so that the touch meant for the factory's request
  signs something else; the verifier then sees a signature over the wrong message, refuses it, and the operator is
  asked again, which is the visible sign. It can also post a notification that looks like the factory's; the code in
  it resolves to no request, so the command refuses. Both are corpus rows; the first is a `known-gap`.
- The OS notification is attributed to the scripting tool, not to the factory. Its text is the only mark of origin.
- An operator away from the machine learns of a request from the inbox only when some machine of theirs fetches.

## Re-evaluate when

A presence key can show what is signed; the operator session shows the typed code is skipped or resented; a third
channel is asked for.
