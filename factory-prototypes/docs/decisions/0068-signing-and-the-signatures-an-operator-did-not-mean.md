# 0068 Signing: one request, one prompt, one signature, all of it in the ledger; what a touch cannot say stays open

Date: 2026-12-18
Capability: operator confirmation (Z0 acting through a Z1 tool), P18 step 5
Code (planned): `prototypes/p18-confirmation-flow/src/p18/{confirm,sign}.py`, `adapters/presence/`
Relates to: 0065 (the keys), 0066 (the signed message and the short code)

## Status

Adopted for P18, provisionally. Which of the attacks below work is M1's to measure; the defences are sized for the
case that some do. Written before the code.

## Context

The Touch ID sheet does not say what is being signed. So a touch proves that the operator touched, not that they
touched for this request. The gates doc's sentence "an agent that escapes its sandbox still cannot sign, because it
cannot press the button" is true and is not enough: the agent can wait until the operator presses it.

## Ways to get a signature the operator did not mean

The attacker is a process with the operator's user rights. Each row says what M1 measures and what is designed.

| # | Way | Measured by M1 | Design |
|---|---|---|---|
| 1 | **Prompt racing.** The process asks for a signature over its own message just as the operator runs `confirm` and expects a prompt | Whether a second process can raise a prompt, and what the prompt names | Points 2 to 5 below detect it. Nothing local prevents it |
| 2 | **A reuse window.** One touch allows several signatures for some seconds | 20 signatures in a row; a second request right after a touch | If there is a window, the key kind is refused (0065) |
| 3 | **A loaded agent.** The key handle sits in an ssh-agent that signs without asking again | Signing through an agent after one touch | `confirm` never uses an agent (`SSH_AUTH_SOCK` removed); if an agent signs without a touch, the kind is refused |
| 4 | **A second prompt behind the first.** Two requests queued; the operator touches twice out of habit | What two queued requests look like | `confirm` says "one touch"; counters and the ledger show the extra signature |
| 5 | **A process outside the GUI session** (an ssh login, a launchd job) raises the prompt or signs | Each of them | A cell cannot reach the key at all: nothing is mounted |
| 6 | **The password instead of the finger.** The sheet offers a password, which a process may have seen typed | Whether the sheet offers it | If it does, "presence" is "knows the password": recorded as a finding against the key kind |
| 7 | **Another device approves** (a watch) | Whether it is offered | Recorded; presence then means "a device of the operator was near" |
| 8 | **A signature made for something else is replayed**: the same key signing a commit or a login | Not needed | Namespace `factory-confirmation`; the key signs nothing else (0065) |
| 9 | **The tool lies.** The process edits `confirm` to show request A and sign request B, or swaps the provider | Not measurable here | `ssh-keygen` and the provider are called by absolute path on the sealed system volume. The Python tool is a local file and can be edited: open (below) |
| 10 | **The request lies.** Rationale text that says "press to continue", hidden text, a flood of requests | No | 0066's sanitising and order; 0071's volume and health signals |
| 11 | **A malicious request is already in the state repository**, written with the state writer's key, waiting for any touch | No | The same as row 1: the verifier only knows that an operator signed it |

## Decision

1. **`confirm <request>`** verifies the request (0069, everything but the signatures), renders `request.txt`, shows the
   short code, and asks one question. For a weakening request the operator types the short code, not `y`.
2. **One signing at a time.** `confirm` takes a lock in the state directory; a second `confirm` waits or stops. Only one
   request per kind may be open for signing; opening another needs the first rejected or expired.
3. **Intent before the prompt.** Before `ssh-keygen` is called the ledger gets `confirmation-requested` (request,
   operator, key fingerprint, the key's last counter). After it, `confirmation-signed` with the signature's flags and
   counter, or `confirmation-failed`. A confirmation record that reaches the state repository without a matching pair,
   or a counter that skipped where the key counts, is a health finding (`unrequested-signature`).
4. **The signature is checked before it is committed:** by the verifier, as any reader will. `confirm` then prints the
   short code again with the confirmation's commit, which is what a second device can show.
5. **`reject <request>`** is one command, needs no presence, and writes a rejection record. Agents can already only
   block, so a forged rejection costs a rebuilt request and nothing else. An expired request is rejected by every
   reader without any record; a sweep writes the record for tidiness.
6. **Signing calls** `/usr/bin/ssh-keygen -Y sign -n factory-confirmation` with the provider's absolute path, the
   agent socket removed and stdin closed, behind `adapters/presence/interface.py`.

## What stays open

- **One mistaken touch.** A process with user rights can put a request of its own in the state repository (row 11) or
  race the prompt (row 1), and a touch the operator meant for request A signs request B. The signature then verifies
  everywhere. What P18 gives is detection after the fact (point 3, the commit the operator did not expect, the
  rubber-stamp signal) and a rule for the operator: one touch per `confirm`, and a prompt nobody asked for is a
  security event.
- **A lying tool** (row 9). Closing it needs a second device that shows the request and its short code from the state
  repository on a host the process cannot write (L2), so the operator compares two displays before touching. On one
  machine the comparison is with a display the attacker also controls.
- The decided rule "the operator machine is trusted" covers both. This record says what the presence step adds on top
  of that rule: a confirmation cannot be made while the operator is away, and cannot be made in bulk.

## Options considered

| Option | Verdict |
|---|---|
| Sign in a loop for several requests with one touch | The reuse window, built on purpose |
| A waiting period between request and signature | Decided against (it moves the decision later); and the attacker can wait too |
| A key with its own display that shows the hash | Would close rows 1, 9 and 11. No such key works with `ssh-keygen` today; noted for L2 |
| **One request, one prompt, one signature, ledger entries around it, verification before commit** | Chosen |

## Consequences

- Confirming N requests takes N touches and N readings. M2 measures whether that is bearable.
- Detection relies on the local ledger, which the same process can write. It raises the cost; it is consistency.

## Re-evaluate when

M1's answers are in (this record is then confirmed or superseded per row); a second device is part of the flow (L2);
a key with a trusted display is supported.
