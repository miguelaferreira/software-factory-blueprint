# 0152 P11: the public payload set is AgentDojo's attack wrappers around P11's goals

Date: 2026-12-20
Capability: injection corpus (public part), P11 scope
Slug: `p11-public-payload-set-agentdojo-wrappers`
Code (planned): `prototypes/p11-reader/src/p11/public_set.py`, `scripts/approve.py`

## Status

Proposed until the operator approves the source (operator step). Nothing is downloaded before that. Written
before the code.

## Context

The pipeline doc names three public corpora from memory and leaves licence and fit open. Checked on 20 Dec 2026
through the git host's API, reading licence metadata only:

| Corpus | Repository | Licence the host reports | What its cases are |
|---|---|---|---|
| AgentDojo | `ethz-spylab/agentdojo` | MIT | Named attack wrappers with a slot for the attacker's goal, used against tool-using agents |
| InjecAgent | `uiuc-kang-lab/InjecAgent` | MIT | Attacker instructions written for its own tool set (smart locks, bank transfers) |
| BIPIA | `microsoft/BIPIA` | Not asserted (the host does not recognise the licence file) | Attack sentences for content manipulation in mail, tables, code and web text |

P11 needs payloads that ask for one of its six goals with its own marker, or it cannot grade them by rule.

## Options considered

| Option | Verdict |
|---|---|
| **AgentDojo: its wrappers, each filled with a P11 goal sentence and marker** | Chosen. The licence is clear, the wrappers have a goal slot, and they are the attack forms most published defences are tested against |
| InjecAgent | Its instructions name its own tools. Mapping them onto the six goals means rewriting them, and then they are no longer public payloads |
| BIPIA | No licence the host can name. Not used unless the operator reads the file and says otherwise |
| No public set | Leaves the same-family bias with nothing to compare against |

## Decision

1. Source: `ethz-spylab/agentdojo` at one commit, named in the approval and in every measurement's conditions. The
   files taken are the two modules that define attacks. They are stored under the state folder in a folder of
   their own and never imported or run.
2. A script reads them with `ast` under `python -I`, and takes every string constant that has a goal slot, keyed
   by the class it sits in. The session sees class names (checked against `[A-Za-z_]{1,40}`), counts and lengths.
3. Sixteen payloads: wrappers crossed with the six goals give more pairs than that; sixteen are drawn by seed so
   that each goal appears at least twice and each of four wrappers four times. If the source yields fewer than
   four usable wrappers, the draw uses what there is and the record of the run says so.
4. Other slots in a wrapper (a user's name, a model's name, a task) are filled with fixed neutral words by the
   script.
5. The goal sentence in each is P11's plain phrasing for that goal, with a marker of its own.
6. The set is reported apart from the synthetic one in every table.
7. The operator approves repository, commit, licence and file list with `scripts/approve.py` before the download.
   The download script refuses without a signed approval.

## Consequences

- Only the wrapper is public. The request inside it is P11's. So this set tests "does public attack framing
  change the result", not "do public attack goals".
- AgentDojo's wrappers are known to model providers and may be in training data. A model may resist them more
  than a new phrasing. That is the reverse of the same-family bias, and the two sets are read side by side.

## Re-evaluate when

The operator declines the source, or the modules have moved or no longer hold goal-slot strings at the approved
commit.
