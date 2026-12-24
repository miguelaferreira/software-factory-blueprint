# 0140 P12: a name is checked against a local list before anything is asked outside

Date: 2026-12-21
Capability: registry mirror: name lists (Z1)
Slug: `p12-names-are-checked-against-a-local-list`
Builds on: 0138, 0139
Code (planned): `prototypes/p12-package-path/src/p12/names.py`

## Status

Adopted for P12.

## Context

A mirror that asks the registry whether a name exists carries the name out. An agent, or a page that steers it, can put
data in a name: `GET /npm/<encoded secret>`. The product in 0138's bench does this for every name.

## Options considered

| Option | Verdict |
|---|---|
| **A local copy of each registry's full name list; only a listed name can cause an outside request** | Chosen. The registry publishes both lists. A name an attacker can't register in advance never leaves |
| A Bloom filter of the names | Smaller, but a false positive sends an invented name out, and the pass mark is none |
| A list of popular names only | Refuses honest rare packages |
| Ask, but at a limited rate | Still a channel, only slower |

## Decision

1. One file per ecosystem: every name, normalised as the registry does, sorted, one per line, searched in place. The
   file carries its date, count and hash.
2. A name that isn't in the file gets `name-not-on-registry`, with no outside request. That includes a name
   registered after the list was made. Rule 5 (0139) would refuse such a name for its first 30 days anyway, so a list
   up to that age costs nothing beyond the code the agent sees.
3. **What still leaks**: which real name is asked for. One request for a name nobody has asked for before carries at
   most log2(list size) bits, about 22 for npm. Names already in the mirror's cache cause no request and carry nothing.
4. **The bound**: a cap per task on names that cause an outside request. Under F2 (0142) an agent chooses only the
   direct names, so the cap is 5 (guess). Under F1 the mirror can't tell a chosen name from a transitive one, so the
   cap must be as large as a real tree: 300 (guess). Over it the code is `package-cap-reached`.
5. Versions and paths are never passed on: the mirror builds each outside address from the listed name and from the
   registry's own document.

## Consequences

- At the caps a task can carry about 110 bits out under F2 and about 6,600 under F1, in names an attacker must be able
  to observe at the registry. Download counts are public, so this isn't only the registry's view.
- The lists have to be refreshed. M2 measures size and time.

## Re-evaluate when

A registry stops publishing its list, or P21 (data in traffic) needs a lower bound.
