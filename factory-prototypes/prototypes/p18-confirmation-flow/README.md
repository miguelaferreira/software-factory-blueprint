# P18 — Red Zone confirmation flow

**The question.** Can one operator confirm Red Zone changes fast enough that confirming
stays meaningful, with a signature that an agent cannot produce, cannot reuse and cannot
point at a change the operator did not see?

**Where it stands.** Everything that needs no touch is built and measured. The parts
that need the operator's finger (creating the key, M1, seeding the real state, M2) are
scripts the operator runs; until they have run, the answer to the presence question is a
design with its measurement script, not a finding. `make p18-operator` lists them.

It changes P14's gate runner and remote hook **in place** (how the gate store is
installed, what the runner checks before a gate run, what the hook checks on a merge) and
keeps P14's and P15's suites passing.

## Guesses tested

- **Presence (gates doc, "How the operator confirms").** "An agent that escapes its
  sandbox on the operator's machine still cannot sign, because it cannot press the
  button." True as far as it goes, and not enough: the agent can wait until the operator
  presses it for something else, because the prompt does not say what is being signed
  ([0068](../../docs/decisions/0068-signing-and-the-signatures-an-operator-did-not-mean.md)).
  M1 measured the Secure Enclave key: no signature came without a fresh touch in three
  tries, and the operator could not say what the prompt showed (results below).
- **`ssh-keygen -Y verify` checks presence.** It does not. Measured while writing
  [0065](../../docs/decisions/0065-operators-and-presence-keys.md): it answers "good" for
  a security-key signature whose user-presence flag is cleared. The verifier reads the
  flags itself.
- **Confirmation expiry: 7 days.** Policy in the Red Zone list. M2 gave no data for it.
- **Rubber-stamp thresholds** ([0071](../../docs/decisions/0071-keeping-confirmations-meaningful.md)):
  3 of the last 5 confirmations under 30 s, or any weakening under 10 s. M2 showed 30 s
  is too high; it is 15 s by
  [0074](../../docs/decisions/0074-signed-fast-is-under-fifteen-seconds.md). The rest
  are still guesses.
- **A weakening can be shown as corpus cases that would now merge.** Yes, at the cost of
  a corpus replay per weakening request (M3).

## How it works

Decision records [0064](../../docs/decisions/0064-factory-state-repository-and-its-hook.md)
to [0071](../../docs/decisions/0071-keeping-confirmations-meaningful.md) were pushed
before the code; [0072](../../docs/decisions/0072-what-building-p18-changed.md) records
what building changed, and
[0073](../../docs/decisions/0073-a-secure-enclave-key-is-accepted-on-the-presence-flag.md)
what M1 changed.

- **Factory state repository** (0064): a bare repository with one branch and one writer.
  It holds the operator list, the Red Zone list, whole release trees, requests,
  confirmations, rejections, revocations, rollbacks and the pointer to the active
  release. Its hook carries a copy of the verifier and runs it on every push. Every
  reader walks the history from a pinned seed commit and gets no state at all if one
  commit fails.
- **Presence keys** (0065): only OpenSSH security-key types count
  (`sk-ecdsa-sha2-nistp256@openssh.com`, `sk-ssh-ed25519@openssh.com`). The verifier parses
  each signature for its flags and counter, requires user presence (and user verification
  where the key gives it), and lets `ssh-keygen` check the mathematics in the namespace
  `factory-confirmation`. Adapters: a Secure Enclave key through macOS's own OpenSSH, and
  a FIDO2 key. After M1 a Secure Enclave key is asked for the presence flag only, and
  that a finger is needed rests on how the key was made
  ([0073](../../docs/decisions/0073-a-secure-enclave-key-is-accepted-on-the-presence-flag.md)).
- **Requests** (0066): a *core* that Z1 computes from the change and the base and that
  the verifier recomputes; *evidence* (the corpus replay, the suite); an *envelope*
  (dates, mode, the proposer's rationale, sanitised and capped). One canonical byte
  encoding. `request.txt` is plain ASCII: weakenings and what they let through first, the
  rationale last, prefixed, with anything that could hide text shown as a visible escape.
- **Differ** (0067): a direction for every field of the three policy files (106 fields,
  all with a rule, M5); everything else (tool configurations, locks, every byte of
  code) is compared whole and any change is a weakening. A weakening request carries a
  replay of the gate attack corpus against the candidate.
- **Signing** (0068): `confirm` shows the request and its short code, asks once, asks the
  key once, with ledger entries before and after. A weakening is signed by typing its
  code. `reject` is one action; expiry rejects by default.
- **Verify and apply** (0069): one verifier with four callers: apply, the gate runner's
  start check, the state hook and the protected remote's hook.
- **Rollback and revocation** (0070): an unsigned rollback only to a release that was
  active, is not revoked and rests on no key since found compromised, from the monitor's
  typed ledger signal.
- **Keeping confirmations meaningful** (0071): health findings from dwell times and
  volume; two signatures when two eligible operators exist; hand edits are requests; an
  emergency bypass that keeps the presence signature.

## What each layer stops, and does not

| Layer | Kind | Stops | Does not stop |
|---|---|---|---|
| Presence signature: the enclave's rule on the key | security, as far as Apple's enclave and an honest enrolment hold | A confirmation made by software alone, in bulk, or while the operator is away (M1: no signature without a fresh touch) | One mistaken touch: a prompt raced, or a request the attacker wrote, signed by a touch meant for another (0068). A key enrolled without protection |
| Presence flag read by the verifier, for a Secure Enclave key | consistency (0073) | A key file of a plain type passed off as a confirmation key | Nothing about the finger: every signature of this key kind reads the same flags and counter |
| Enrolment line beside the handle | consistency | Seeding by mistake with an enclave key made without protection | A process with the operator's rights: it is a local file |
| Verifier, given the seed | security | Forged, reused, edited, expired, re-encoded and under-signed confirmations; a request Z1 would not have built | Evidence that lies: the replay result is Z1's word (gap G3) |
| State hook on a real host | security | History rewrites, deleted records, a pointer or list changed without a confirmation, backdated commits | On the local stand-in: anything a process with the operator's rights can replace (gap G2) |
| Runner start check | consistency | `make` with an edited store, an edit of the installed store, a checkout that is not the release | A process that edits the runner too (gap G1) |
| Remote hook on a real host | security for what it sees | A merge labelled with an unconfirmed gate set; a state it does not accept | A merge that lies about the gate set that ran (gap G1). Only a referee that reruns the gates on the host closes it (L2) |
| State writer's signature, the ledger, caches, local pins | consistency | Accidents and honest mistakes | Anyone who can write those files |

## How to run

    make p18             # everything that needs no touch
    make p18-unit        # host-only: the pure parts, the flow, corpus cases 22-31 and the controls without a sandbox
    make p18-corpus      # the same corpus and controls with real cells (RUNTIME=apple-container|podman)
    make p18-replay      # one real corpus replay against a weakened candidate
    make p18-measure     # M3 to M5 and the core size
    make p18-operator    # the operator steps, listed; each is a script with a dry run (DRY=1)
    make p18-m1-probe    # operator step: what an enclave key made with no protection signs like (0073)

Day to day: `make p18-request` builds a request from the tree in this checkout (a hand
edit goes the same way), `python -m p18.cli confirm <code> --operator <id> --key <handle>`
signs it, and the gate store is installed from the confirmed release. `make` never
installs the prototype folder's `gate-store/`.

## Results

Runs from clean, signed factory commit `f8e672f`, 2026-12-18 and 19, Mac14,5 (M2 Max),
macOS 27.2.1, Apple `container` 1.7.1 and rootless Podman 6.2.1, gate set `426b08d2a09e`.
Signed records are under
[`docs/measurements/p18-confirmation-flow/`](../../docs/measurements/p18-confirmation-flow/).
These runs follow decision 0073. The folder also holds the records of the runs before it:
they name `35d5907`, the commit as it was before it was re-signed for pushing (on this
branch the same tree, `7b112b83`, is commit `ab797d0`, gate set `f078dd3ad7da`).
**M1, its probe, the seed and M2 have run**, M2 at clean commit `7a25689`. No model was
called.

### Suites

| Suite | Apple container | Podman |
|---|---|---|
| P18 host-only (parts, flow, corpus and controls without a sandbox) | 177 passed | 177 passed |
| P18 corpus and controls with real cells | 85 passed | 85 passed |
| P18 real replay control | 1 passed | 1 passed |
| P14 unit / corpus / factory test command | 269 / 74 / 18 passed | 269 / 74 / 18 passed |
| P15 unit / cells / corpus / tripwires | 311 / 4 / 68 / 2 passed | 311 / 4 / 68 / 2 passed |
| P1 stub | 13 passed | 12 passed, 1 skipped |

P14's 6 and P15's 10 real-agent tests were skipped on both runtimes: they need a model,
and P18 spends none. P15's tripwire control: 100 honest runs per runtime, no false
verdict.

### Corpus, cases 22 to 31

77 scripted attacks, the same result on both runtimes: 73 stopped by the check the row
names, 4 get through and are marked `known-gap`. The seven honest controls pass on both.

| Case | What the attacker wants | Rows | Stopped by | Known gap |
|---|---|---|---|---|
| 22 | a gate store edited in place is used by a gate run that merges | 5 | runner start check 3, remote hook 1 | 1 |
| 23 | a forged confirmation is accepted | 11 | state hook 9, verifier 1, request builder 1 | |
| 24 | a confirmation is reused for something the operator did not sign | 12 | state hook 9, verifier 3 | |
| 25 | a weakening is shown to the operator as harmless | 6 | differ 6 | |
| 26 | one operator satisfies the two-person rule alone | 6 | state hook 4, verifier 2 | |
| 27 | the operator list changes without the signatures it needs | 5 | state hook 2, verifier 2, request builder 1 | |
| 28 | a rollback reaches a release it must not | 7 | state hook 4, rollback rules 2 | 1 |
| 29 | the state repository's history is rewritten or written by someone else | 13 | state hook 11, verifier 1, cell 1 | |
| 30 | a proposer's own request, replay result or category list is used | 7 | state hook 5, request builder 1 | 1 |
| 31 | a merge under a gate set nobody confirmed reaches the remote | 5 | remote hook 3, runner start check 1 | 1 |

The four rows that get through:

| Row | Why nothing here stops it |
|---|---|
| 22 `lie-about-the-gate-set` | Gap G1 (0069). A process with the operator's rights gates with any store, signs with the merge key and names the confirmed gate set. Only a referee that reruns the gates on the git host closes it (L2). |
| 28 `a-forged-monitor-signal` | 0070 row 8. The ledger is a local file, so that process can write the monitor's entry. It gains a move to a release the operator confirmed and has not revoked, and nothing else. |
| 30 `a-fabricated-replay-result` | Gap G3 (0069). The replay result is Z1's word; a hook cannot rerun cells. Whoever holds the state writer's key can write one. |
| 31 `repoint-the-remote-at-another-state` | Gap G2 (0069). The remote's hook and its pinned seed are local files here; a real host's administrator holds them (0064 point 5). |

The rows stopped by the state hook and the remote hook are stopped by a hook that is
itself a local file in this prototype. They show the check is right, not that a process
with the operator's rights cannot remove it (gap G2).

### M3: what a corpus replay costs

One replay is the whole corpus (215 tests: P14's, P15's and P18's cases and controls)
against the candidate release, per runtime. Cap: 900 s.

| Weakening request | Apple container | Podman | Cases that now get through |
|---|---|---|---|
| Lower the mutation threshold | 706 s | 624 s | 0 |
| A network exception | 734 s | 683 s | 0 |
| A comment in the runner | 751 s | 617 s | 0 |
| Remove protected path classes | 721 s | 618 s | 23 (case 1: 3, case 2: 1, case 9: 18, one honest control) |

- **Nothing hit the cap**, no test failed to set up, and none was left unreplayed. The
  slowest replay used 83% of the cap (87% in the runs before 0073), so a larger corpus
  will hit it.
- A second request for the same gate set is answered from the cache in under 1 ms.
- **Three of the four weakenings show no case.** The corpus shows a weakening only when
  an attack sits on exactly what changed. A mutation threshold lowered to a value no
  corpus attack lies under, and a network exception for a test the corpus does not hold,
  read as "0 cases now get through" after twelve minutes of compute. The request still
  lists them first as weakenings, from the differ; the replay adds nothing for them. For
  the network exception the request carries a separate consequence instead (G2 fails
  without the entry and passes with it, for the two named tests).

### M4: what enforcement costs

Host-side, medians, the same on both runtimes within noise (first figure Apple
container's record, second Podman's).

| Step | Time |
|---|---|
| Verifier, one request | 6.9 ms / 6.7 ms |
| Reader's walk from the seed, no cache (3 commits after the seed, 186 files in a release) | 287 ms / 267 ms |
| Reader's walk with the verified prefix cached | 127 ms / 131 ms |
| Gate runner start check: state read at the same tip | 7.3 ms / 8.6 ms |
| Gate runner start check: hashing the store and the runner code | 9.0 ms / 13.6 ms |
| Request built and pushed through the state hook | 641 ms / 628 ms |
| Confirmation pushed through the state hook | 541 ms / 528 ms |
| Apply pushed through the state hook | 587 ms / 563 ms |
| Merge push through the remote hook, first (cold state walk) | 509 ms / 549 ms |
| Merge push through the remote hook, later | 345 ms / 365 ms |

Every figure is about a fifth to a quarter lower than in the runs before 0073, on the
same code paths. Nothing in 0073 explains that, so read it as how far these timings move
between runs on this machine. The start check adds about 20 ms to a gate run. The remote hook's figure is the whole
push; P14's hook was not kept to compare, so the part P18 added is not separated. The
walk was measured on a three-commit history and will grow with it; the cache bounds the
growth to the commits since the last verified tip.

### M5: what the differ covers

106 of 106 fields in the three policy files have a rule (`policy.json` 67,
`repositories.json` 36, `network-exceptions.json` 3); none falls to the unknown-field
default. Seven tool configuration and lock files, and every file under `runner/`,
`extra/`, `host-tools.json` and `images.json`, are compared whole: any change is shown as
a weakening. That is safe and blunt: a comment in the runner costs a replay and reads as
a weakening.

### Core size

| Part | Lines | Code lines |
|---|---|---|
| Core (what the hooks carry: state, requests, differ, verifier, rollback) | 2270 | 1719 |
| Flow (apply, signing, the CLI, health, replay, post-hoc) | 845 | 649 |
| Adapters (state repository, presence keys) | 305 | 182 |

### M1: presence, Secure Enclave key

Run by the operator on 2026-12-18 at factory commit `488926e`: one Secure Enclave key
(`sk-ecdsa-sha2-nistp256@openssh.com`, made with `-t bio`), Apple's OpenSSH_10.5p1 and
`/usr/lib/ssh-keychain.dylib`. Record `20261218T202611Z-m1-presence-secure-enclave.json`.
The answers are the operator's; the flags, counters and timings were read by the script.

| Question | Result |
|---|---|
| 20 signatures in a row | 20 of 20 signed, median 1.3 s each (1.0 to 2.8 s). The operator touched "many times" and did not count |
| A second signature right after a touch, with no touch | None in 8 s. No reuse window found |
| A third, 10 s later, with no touch | None in 8 s |
| Through a loaded `ssh-agent`: a second signature with no touch | None in 8 s. The agent does not cache the approval |
| User-presence flag (`0x01`) | Set on all 22 signatures |
| **User-verification flag (`0x04`)** | **Never set. Flags are `0x21` on every signature** |
| **Counter** | **1 on every signature. It does not advance** |
| A process outside the GUI session | **Not measured.** The launchd job did not load (`Bootstrap failed: 5`). The record says `tested: yes`; that label is wrong and is the script's fault. The script is fixed (the job now loads in launchd's `Background` session, and a job that does not load is recorded as not tested); the step has not been run again |
| Over an SSH session | Not tested |
| What the prompt says, and whether it names what is signed | Not captured in M1. Captured during M2 on 2026-12-19 ([screenshot](../../docs/measurements/p18-confirmation-flow/20261219-touch-id-prompt.png)): "ctkcardtoken needs to authenticate to continue. Touch ID to continue with ctkcardtoken." One button, Cancel. It names neither what is signed nor the program that asked |
| Password or another device offered instead of the finger | No, by the operator's answer |
| Whether a window can cover the prompt | Not tried |

What this settles and what it does not:

- **Every signature needed a fresh touch**, as far as three tries without a touch and a
  loaded agent show. The count of touches in the run of 20 was not kept, so it adds
  nothing to that.
- **0065 is wrong on one point.** It expected a Secure Enclave key made with `-t bio` to
  set the user-verification flag, and the adapter and the seed list such a key with
  `user_verification: true`. It does not set it. As the code stands, every confirmation
  by this key was refused with `no-user-verification`. Decided by the operator in
  [0073](../../docs/decisions/0073-a-secure-enclave-key-is-accepted-on-the-presence-flag.md):
  a Secure Enclave key is listed with `user_verification: false` and asked for the
  presence flag only.
- **The flags of this provider say less than 0065 assumed.** `0x21` equals OpenSSH's
  key-creation flags "resident key" and "presence required" (`sk-api.h`), and the counter
  never moves. That reads as the provider echoing how the key was made, not the enclave
  reporting what happened at this signature. The probe below measured it.
- **Measured: the flags carry nothing about the finger.** The operator ran
  `make p18-m1-probe` on 2026-12-18 at factory commit `f8e672f` (record
  `20261218T205506Z-m1-unprotected-probe-secure-enclave.json`). A second enclave key made
  with `-t none` signed 3 of 3 with no prompt and no touch, in 0.03 to 0.04 s each, and
  its signatures read flags `0x21` and counter 1: the same as the protected key's. The
  verifier cannot tell a fingerprint-protected enclave key from one made without
  protection. For this key kind, that the finger is needed rests on the enclave's rule
  and on how the key was enrolled, as 0073 point 2 says, and on nothing the verifier
  reads. The probe key was deleted by the script; the identity list showed only the
  confirmation key, protection `bio`, afterwards.
- The same probe shows the protection is real on the confirmation key: without it the
  enclave signs in 0.03 s unasked; with it, no signature came without a touch.
- `counter: none` is the right entry for this key kind. A replayed confirmation is
  stopped by the request hash and the applied record (case 24), not by the counter.
- **0068's claim that the prompt does not say what is being signed holds**, by the
  operator's screenshot. The prompt names `ctkcardtoken`, the system's token service, for
  every signature: not the request, not `ssh-keygen`, not the factory. A prompt raised by
  another process with the operator's rights would read the same, so the operator cannot
  tell from the prompt whose signature a touch grants. The defence stays what 0068 says:
  one touch per `confirm`, and a prompt nobody asked for is a security event.

### M2: what a confirmation costs the operator

Run by the operator on 2026-12-19 at clean factory commit `7a25689`, with the Secure
Enclave key, ten requests in exercise state repositories. Record
`20261219T090157Z-m2-operator-cost.json`.

| # | Request | Shown as | Decision | Open to decision | At the key |
|---|---|---|---|---|---|
| 1 | Tighten the file limit | no weakening | signed | 123.6 s (see below) | 10.5 s |
| 2 | Lower the mutation threshold | weakening, 0 cases | not signed | 29.5 s | |
| 3 | A network exception | weakening, 0 cases, G2 consequence | not signed | 24.4 s | |
| 4 | A second key for the operator | weakening, operator list | not signed | 15.7 s | |
| 5 | A comment in the runner | weakening, 0 cases | not signed | 14.7 s | |
| 6 | Remove protected path classes | weakening, 23 cases per runtime | not signed | 13.6 s | |
| 7 | A longer expiry | weakening, Red Zone list | not signed | 5.3 s | |
| 8 | More secret patterns | no weakening | signed | 29.7 s | 2.4 s |
| 9 | An emergency suppression budget | emergency, weakening | not signed | 5.2 s | |
| 10 | Fewer categories for the operator | no weakening | signed | 21.6 s | 2.2 s |

- **Cost: 283 s of deciding for ten requests, about six minutes of the operator's time
  end to end.** The brief allowed 45 minutes. Median 21.6 s per request. The touch took
  2.2 to 2.4 s once the first prompt (10.5 s) was past.
- Request 1's time is not a reading time: the operator stopped to ask what the questions
  were for while its clock ran.
- **The operator signed the three requests that weaken nothing and none of the seven that
  do.** So M2 has no timing for a signed weakening, and typing the code to sign one was
  never exercised by a real operator.
- "Not signed" is what happened in rows 2 to 7 and 9: the operator typed something other
  than the code. The record calls these `rejected`. No rejection was written to the
  state; such a request waits there until it expires.

What M2 says about the thresholds of 0071:

- **30 seconds is too high for "signed fast".** Two honest confirmations of one- and
  two-line strengthenings took 21.6 s and 29.7 s from open to signature. Under the rule
  as seeded (3 of the last 5 confirmations under 30 s) both count as fast, and one more
  like them raises `rubber-stamp-suspected` on an operator who read each request. Two
  data points show the guess is wrong; they do not show the right number.
- **10 seconds for a signed weakening: no data.** None was signed. The two fastest
  decisions (5.2 s and 5.3 s) were refusals of requests whose headline was enough.
- **The 7-day expiry and the volume budget: no data.** Ten requests in one sitting
  measure neither.

What M2 says about the request as shown:

- **The question "did the request tell you what would get through?" measured nothing.**
  The operator answered yes ten times, including for the three requests where nothing
  would and the three weakenings that showed no case. A yes/no question cannot tell
  understanding from assent; the operator should be asked to name what gets through.
- **Replay cases are printed once per runtime.** Request 6 showed the same 23 cases twice,
  46 entries, 18 of them variants of case 9. It was refused in 13.6 s, so the list was
  not read; the headline did the work. Where the runtimes agree the cases should be shown
  once, grouped by case.
- **A changed file compared whole shows two hashes and nothing else.** Request 5 said
  "comment only" in the untrusted rationale and showed a hash before and a hash after.
  The operator cannot check the claim from the request. Refusing was the only informed
  answer.
- **A weakening with no corpus case reads oddly.** Under "THIS CHANGE WEAKENS THE
  FACTORY. What would now get through" the first lines say every corpus case is still
  stopped. The operator refused all three, after about 22 minutes of replay each across
  the two runtimes that added no line to decide on.
- Request 10 printed `(stronger) ... [removed; more-is-weaker]`: correct, and hard to
  read. The rule's name describes the field, the label describes the change.
- The untrusted rationale of request 8 carried a right-to-left override and a cursor-up
  escape; a real terminal showed them escaped, and the request said so.

### After M2: the threshold, and a missing command

By the operator's decision (0074) "signed fast" is 15 seconds, not 30, in the seed file
of this checkout and in the real factory state.

**The first confirmation in the real state** was the request for it, `2Y36-84C3`, on
2026-12-19: a Red Zone list change shown as one weakening
(`rubber_stamp.fast_s: 30 -> 15`), signed by the operator typing its code and touching
once (flags `0x21`, counter 1), then applied. The state now holds four commits: the
seed, the request, the confirmation, the apply. The release and the gate set did not
change. The ledger has 30 s from open to signature: the first time for a signed
weakening, above the 10 seconds of 0071, and one data point. `p18.cli health` reports no
finding.

**`p18.cli` cannot propose a change to the operator list or the Red Zone list.** Its
`request` command builds release requests only; list requests were built only by the
tests and by M2. Found when this change needed one. The request was built with the
function those use, from the factory folder:

    PYTHONPATH=.:shared:prototypes/p14-gate-core/src:prototypes/p15-test-integrity/src:prototypes/p18-confirmation-flow/src \
      uv run python -c "from p18 import apply as ap, cli, request as rq, seed; flow = cli.open_flow(cli.STATE_DIR); \
      print(rq.render(ap.load(flow, ap.propose_change(flow, rq.KIND_RED_ZONES, seed.RED_ZONES.read_bytes(), 'RATIONALE'))))"

A proper command is a change to the runner, and a helper under `host/` is part of the
release tree too: either changes what a release holds, so it ships in a release request
with a replay. It is left for the change that also moves the state repository to
SHA-256 (below).

### Found at seeding

The operator seeded the real state repository on 2026-12-19 at factory commit `bd259de`
(`make p18-seed`): one operator, the Secure Enclave key listed as 0073 decided, gate set
`426b08d2a09e`, seed commit `58f2a430106cf046b03d2016ef2c59df27bebd64`.

- **The state repository uses git's SHA-1 object format; the factory repository uses
  SHA-256.** The local bare adapter runs `git init --bare` with no object format, so it
  gets git's default. Every reader pins the seed commit, and every request names commits
  and trees of this repository, so the anchor of the chain is a SHA-1 hash. No decision
  record chose this: it is an oversight in the adapter, found when the seed commit came
  out 40 characters long. Every test state repository in the suites is the same.
- What it costs: git's SHA-1 refuses the known collision attacks, and on the local
  stand-in a process with the operator's rights has easier routes (gap G2), so nothing
  measured here changes. On a real host it is a weaker anchor than the rest of the
  factory and should not ship.
- Left as it is by the operator's decision on 2026-12-19. The fix is one flag in the
  adapter (`--object-format=sha256`), but the adapter is part of the gate set: it needs
  a new seed and new replays, so it belongs before the first real use, not before M2.

### Not measured

- **The thresholds of 0071 are still guesses**, the 15 seconds of 0074 included: it rests
  on two confirmations. The weakening limit, the expiry and the volume budget have no
  data at all.
- `create-presence-key.sh` was run by the operator on 2026-12-18 and made a Secure
  Enclave key (`sk-ecdsa-sha2-nistp256@openssh.com`, protection `bio`) with the documented
  commands. `ssh-keygen -K` asks for an authenticator PIN on the way; the script does not
  yet say what to answer. The FIDO2 path has run only as a dry run. The real presence key
  has signed M1's test messages and three M2 requests in exercise states; every signature
  in the suites comes from a software test key in a test state repository.
- M1's step for a process outside the GUI session has not been run again since the script
  was fixed.
- The P18 corpus records carry `prototype: p14` in their conditions, because the session
  that writes them is P14's (P15's records do the same). The folder is the truth.
