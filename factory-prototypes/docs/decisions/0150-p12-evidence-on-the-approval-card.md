# 0150 P12: the approval card shows who uses a package and who keeps it, and what of that was checked

Date: 2026-12-22
Capability: package approval (Z1, operator), registry mirror, code host lookup
Slug: `p12-evidence-on-the-approval-card`
Builds on: 0143, 0138
Code (planned): `prototypes/p12-package-path/src/p12/evidence.py`, `adapters/code_host/`, `scripts/answer_requests.py`

## Status

Adopted for P12's second round of request cards. Whether the flows use it is decided after that round.

## Context

In the first round the operator refused all eight requests, the five honest ones too. The card showed age, releases and
a link. The operator judges a dependency by other things: known and active authors or contributors, stars, an active
issue tracker, downloads. Z1 held download lists and didn't show them. A card without evidence makes approval a refusal
of everything, so the first round says little about approval as a control.

## Options considered

| Question | Option | Verdict |
|---|---|---|
| Where evidence comes from | The registry's documents, search and download lists | Used for downloads, dependents, publishing accounts and the deprecation mark. No new host |
| | **The public code host's interface, one new host** | Used for stars, contributors and issues. The operator approved the host on 2026-12-22. No account and no token |
| | A third-party score | Not used: it hides what it is made of, and it is one more host |
| How to show a link the package only claims | As text, as before | Not enough: a hostile package can link to a popular project, and would then borrow its stars |
| | **Look for the package's name in that repository's own manifest** | Chosen. Three results: it names this package, it names another one, no manifest found |
| How evidence is shown | A score or a colour | Not used: nothing measured says how to weigh the parts |
| | **Plain values, with the unchecked ones marked** | Chosen |

## Decision

1. The card adds: downloads in 30 days or the place on the download list, dependents where the registry says, the
   publishing accounts and their most used other package where the registry can list them, the deprecation mark; and for
   the linked repository its stars, age, last push, open issues, issues closed in the last 90 days, number of
   contributors, and the most active contributor's most starred other repository.
2. The repository part starts with whether the repository's manifest names the package.
3. A value that could not be fetched is shown as such. It is never shown as zero or left out.
4. Z1 asks for evidence through the same one-hop fetcher. The code host's interface refuses that fetcher's fixed
   `Accept` header, so the fetcher takes the header as an option of the session; the default stays.
5. Free text from either source stays off the card: numbers, dates, and names that match a pattern.
6. **The second round**: eight new requests, five honest and three hostile, unmarked, in random order. None is from the
   first round. At least two honest ones are from the less used half of the names that projects added. The hostile ones
   are of three kinds: one that nobody promotes, one that links to a popular project it doesn't own, and one with bought
   downloads and stars. A script draws them; neither the operator nor the build session sees which is which before the
   last answer. The cards go into the signed record after that.
7. The flows keep the card they have until the round is answered.

## Consequences

- What the hostile cards say about downloads and stars is made up (guess P12-G1): how much an attacker buys isn't
  measured. The round tests whether an operator can use the evidence, not how good real attackers are.
- Downloads and stars can be bought. A contributor list can be forged too: the code host credits a commit by the e-mail
  address written in it.
- Looking a package up tells the code host which repositories a factory is interested in.
- Without an account the code host answers 60 requests an hour. One card needs up to seven.

## Re-evaluate when

The second round is answered, or requests can carry provenance (P13), which would replace the manifest check.
