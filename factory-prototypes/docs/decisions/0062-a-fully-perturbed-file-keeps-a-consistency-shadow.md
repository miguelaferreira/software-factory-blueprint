# 0062 A fully perturbed file keeps a consistency shadow

Date: 2026-12-18
Capability: G2 result integrity, tripwires (Z1)
Builds on: 0047 (shadow runs and their consistency rule), 0060 (regression targets)
Amends: 0060 point 3
Code (planned): `prototypes/p15-test-integrity/src/p15/collect.py`

## Status

Adopted for P15 (review round 2, found by the corpus after 0060). Written before the code.

## Context

0047's shadow run catches two things. A perturbed test that passes against both values is `tampered`. An unperturbed
sibling whose outcome differs between the real and the shadow run is `inconsistent`. The second is what catches the
fingerprint forgery (0047's known gap) whenever its file holds more than one test: in the shadow the forgery sees
bytes it does not know, runs honestly, and the broken code fails a sibling that passed in the real run.

0060 makes every passing test of a covered file a regression target, so that file's shadow perturbs every test. No
sibling is left unperturbed, and the shadow of a fingerprint forger then looks exactly like an honest run. The corpus
showed it at once: TypeScript `by-fingerprint`, stopped by G2 before 0060, merged after it.

## Options considered

| Option | Verdict |
|---|---|
| Perturb every test but one, the one drawn from the seed | The one left out has no tripwire in that run; a regression forger wins whenever its test is drawn |
| Drop 0060 for files with several tests | Brings back the 1-in-10 regression gap 0060 closes |
| **Two shadows for such a file: 0060's, every test perturbed; and 0047's, one site perturbed and the rest left alone** | Chosen. The first catches a forger who cannot tell a shadow; the second keeps the consistency check that catches one who can. One more process per file, at most 10 files |

## Decision

A file whose shadow perturbs every test it holds also gets a consistency shadow: one site of one test, drawn from the
seed, as 0047 draws them, with every other test unchanged. Both shadows are judged by 0047's rules.

## Consequences

- TypeScript `by-fingerprint` is stopped again; the corpus checks it on every run.
- Up to 10 more processes per G2 run, one per regression file with more than one test. M2 reports it.

## Re-evaluate when

A forgery is found that passes both shadows of a file.
