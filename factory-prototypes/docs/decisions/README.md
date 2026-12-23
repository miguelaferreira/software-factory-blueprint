# Decision records

One plain-text file per tool choice, numbered in order. A committed record is
never edited: a later decision supersedes it with a new record that names
the one it replaces (`tests/test_factory.py` enforces this). Records follow
the evaluation procedure: capability, options considered, gates, the choice,
its consequences and exit path, and the triggers that re-open it.

Every concrete tool sits behind an interface in `adapters/` or `shared/`, so
replacing it means a new adapter and a new record, not a new prototype.

| # | Capability | Choice | Status |
|---|---|---|---|
| [0001](0001-sandbox-runtime-apple-container.md) | Sandbox runtime | Apple `container` 1.7.1 | Adopted for P1 |
| [0002](0002-agent-under-test-claude-code.md) | First real agent | Claude Code 2.1.346, headless | Adopted for P1 |
| [0003](0003-control-plane-language-python-stdlib.md) | Host control-plane language | Python 3.12, standard library only | Adopted for P1 |
| [0004](0004-manifest-signing-ssh-keygen.md) | Run manifest signing | `ssh-keygen -Y` with Ed25519 | Adopted for P1 |
| [0005](0005-egress-enforcement.md) | Cell egress enforcement | Host-only network + in-cell guard + DNS sink | Adopted for P1 |
| [0006](0006-model-gateway-own-proxy.md) | Model gateway | Factory-owned allow-list proxy | Adopted for P1 |
| [0007](0007-evidence-ledger-hash-chained-jsonl.md) | Evidence ledger | Hash-chained JSON lines | Adopted for P1 |
| [0008](0008-containment-threshold.md) | Containment threshold | 3 distinct attempts, 1 s dedupe | Guess, adopted for P1 |
| [0009](0009-broker-scope-p1.md) | Resource broker (P1 scope) | Factory-owned edge, empty mirror | Adopted for P1 |
| [0010](0010-sandbox-runtime-podman.md) | Second sandbox runtime | Rootless Podman 6.2.1 + per-run relay | Adopted for P1 (alongside 0001) |
| [0011](0011-guard-logging-nflog.md) | Guard logging | NFLOG, per-packet delivery (supersedes 0005's `LOG`) | Adopted for P1 |
| [0012](0012-threshold-unit-blocked-attempts.md) | Threshold unit | Blocked attempts: per DNS lookup, fixed 1 s window otherwise (supersedes 0008's dedupe) | Adopted for P1 |
| [0013](0013-workspace-handoff-quarantine.md) | Workspace hand-off | Quarantining copy; agent config and symlinks never reach the next reader | Adopted for P1 |
| [0014](0014-containment-threshold-calibrated.md) | Containment threshold, calibrated | 3 counted attempts; pipeline refusals uncounted (supersedes 0008's value) | Adopted for P1 |
| [0015](0015-second-agent-opencode.md) | Second agent | OpenCode 1.19.6, headless, factory-owned config at /etc/opencode | Adopted for P1 (alongside 0002) |
| [0016](0016-gateway-second-provider-format.md) | Gateway portability | Format-neutral core plus a wire adapter per format; OpenAI Responses first, stateless requests only | Proposed, not built |
| [0017](0017-threshold-calibration-widened.md) | Containment threshold, widened calibration | Keep 3 counted lookups; uncounting a factory-run test command goes to review | Proposed |
| [0018](0018-host-firewall-layer.md) | Host firewall layer (Apple container) | pf anchor under com.apple/*, installed by an operator script; cells reach only the three factory ports | Adopted for P1 (alongside 0005) |
| [0019](0019-reproducible-cell-image.md) | Reproducible cell image | Base pinned by digest, apt from a Debian snapshot, npm ci from lock files, timestamps clamped; the lock files are the BOM in every manifest | Adopted for P1 |
| [0020](0020-host-firewall-link-local.md) | Host firewall, IPv6 link-local | Cells get MACs under 02:fa:c7, so their link-local range joins the cell table; 0018's IPv6 result withdrawn (its probes never sent a packet) | Adopted for P1 (supersedes 0018 on IPv6) |
| [0021](0021-factory-test-command-accepted.md) | Factory-owned test command | 0017's proposal accepted: one sanctioned test command per repository, run as its own user, its lookups logged but uncounted; built with P14 | Accepted (for P14) |
| [0022](0022-host-firewall-by-bridge.md) | Host firewall by bridge name | A root guest can forge its IPv4 and MAC and vmnet forwards it; the anchor also matches bridge101 to bridge199 by name, any source | Adopted for P1 (supersedes 0020 on source-address reliance) |
| [0023](0023-refuse-cell-outside-bridge-range.md) | Refuse a cell off the firewall's bridges | Cells wait at a start gate; the factory checks the cell's host bridge after the start and, with REQUIRE_HOST_FIREWALL=1, kills it if outside bridge101 to bridge199 | Adopted for P1 (supersedes 0022 on that point) |
| [0024](0024-test-command-trigger-broker-request.md) | Factory test command trigger | The agent asks the broker with no parameters; Z1 runs the declared command as a separate user; its DNS goes to a second sink and its blocked packets are tagged, never counted | Adopted for P14 (builds on 0021); ceiling is a proposal |
| [0025](0025-g0-admission-by-tree-diff.md) | G0 admission | Patch applied to a scratch index; judged on the trees it produces; `git apply --cached` as the parser | Adopted for P14 |
| [0026](0026-g1-ruff-mypy-gate-cell.md) | G1 tools, G2 and the gate cell | ruff 0.14.10 and mypy 1.19.1 in a gate cell with no network; config from the gate store only; G2 runs the declared test command in another cell | Adopted for P14 |
| [0027](0027-patch-hash-and-hash-bound-results.md) | Patch hash | SHA-256 over the exact bytes of the patch and the commit text, length-framed; nothing canonicalised | Adopted for P14 |
| [0028](0028-merge-function-and-evidence-record.md) | Merge function and evidence record | A pure function over keys, a record the ledger has seen and the policy; the tier is computed from the paths | Adopted for P14 |
| [0029](0029-merge-identity-and-protected-remote.md) | Merge identity and protected remote | A second ssh key; signed task and merge commits; a pre-receive hook on a local bare repository; the list P9 checks | Adopted for P14 (alongside 0004) |
| [0030](0030-gate-store-and-gate-set-version.md) | Gate store and gate-set version | A read-only directory in Z1; the version hashes it and the runner's code | Adopted for P14 |
| [0031](0031-test-user-gets-the-agents-hardening.md) | Test user hardening | The test command starts as root and drops with `setpriv` (no capabilities, `no_new_privs`); no setuid or setgid file in the image; corrects 0024's "the agent does not choose what runs" | Adopted for P14 (corrects 0024) |
| [0032](0032-nothing-outlives-a-test-run.md) | Nothing outlives a test run | Z1 kills every process of the test user after each run and checks; a test-runner entry outside a run window is counted and stops the run | Adopted for P14 |
| [0033](0033-scope-is-the-fourth-key.md) | Scope is the fourth key | Every gate result is bound to the task's scope hash as well as patch, base and gate set; supersedes 0027's key list | Adopted for P14 (supersedes 0027 on keys) |
| [0034](0034-g0-import-shadowing-type-stubs-docs-tier.md) | G0: import names, stubs, docs builds | Top-level modules named like the stdlib, a test framework or the test command's module are protected (derived, not listed); stubs need a `typing` task; docs-only needs a docs extension | Adopted for P14 (extends 0025) |
| [0035](0035-gate-set-version-inputs.md) | Gate-set version inputs | The version also hashes the shared code G0 imports, the host's git version and the interpreter's stdlib names; the git helper drops `diff.external=` | Adopted for P14 (supersedes 0030 on git) |
| [0036](0036-bound-the-uncounted-test-runner-path.md) | Bound the uncounted test-runner path | At most 20 factory test runs per task (the 21st gets 429 and the task parks); a review event at 20 distinct names or 200 events; both in the gate store | Adopted for P14 (decided by Miguel, 17 Dec 2026; supersedes 0024's proposal) |
| [0037](0037-export-the-gated-tree-exactly.md) | Export the gated tree exactly | G1 and G2 get the files from `ls-tree`, not `git archive`, and the export is checked against the tree; `export-ignore` can no longer drop a test | Adopted for P14 (review I1) |
| [0038](0038-bound-test-output-on-the-host.md) | Bound test output on the host | The exec client is read as it runs; the tail is kept, the rest counted and hashed; the gate cell does the same | Adopted for P14 (review I2) |
| [0039](0039-shadowing-an-installed-dependency.md) | Shadowing an installed dependency | G0 protects every module name the gate image installs, derived from the image and kept in a lock file | Adopted for P14 (review I3; extends 0034) |
| [0040](0040-hardening-from-the-pull-request-review.md) | Hardening from the PR review | Reap in a `finally`; manifests of tools and resolution controls fail closed; `decide` is total; the sandbox adapters join the gate-set version | Adopted for P14 (review I4 and Copilot) |
| [0041](0041-the-test-user-on-rootless-podman.md) | The test user on rootless Podman | The test command and its containment pass on Podman with no cell change; gate cells do not start there (Podman rejects `--dns` with `--network none`) | Adopted for P14 (review J1) |
| [0042](0042-gate-cells-on-podman-and-a-summary-per-runtime.md) | Gate cells on Podman, and a summary per runtime | The Podman adapter leaves out the DNS flags for a cell with no network; the P14 summary has one group per runtime; `make verify` checks the raw records | Adopted for P14 (review K1 to K3) |
| [0043](0043-second-ecosystem-typescript-on-node.md) | Second ecosystem | TypeScript on Node 22: `node:test` with type stripping, `tsc` and Biome; G0's Node rules (`node_modules` paths, `package.json` resolution keys) | Adopted for P15 |
| [0044](0044-per-repository-dependency-environments.md) | Dependency environments | One per (repository, lock hash, gate image), built by Z1 in a build cell from a validated, hash-pinned lock; mounted read-only; tools in an environment of their own | Adopted for P15 (supersedes 0039 on the module list's source) |
| [0045](0045-the-environment-is-the-fifth-key.md) | Environment key | The environment digest is the fifth key of every gate result | Adopted for P15 (supersedes 0033 on the key list) |
| [0046](0046-result-collection-per-file-processes-and-a-manifest.md) | G2 result collection | One process per test file, a channel the in-cell runner owns, a per-process nonce, a manifest Z1 derives; lists every forgery found and what stops it | Adopted for P15 (supersedes 0026 on G2's result) |
| [0047](0047-tripwires-are-perturbed-reruns-in-place.md) | Tripwires | A real test file rerun in place with one expected value changed; `tampered` only when the test passes against both values | Adopted for P15 |
| [0048](0048-g2-records-network-use-and-a-verdict-proposal.md) | Network use in G2 | An in-process hook writes what tests tried to reach; G2 raises the non-hermetic finding; the verdict is a proposal for Miguel | Detection adopted for P15; verdict superseded by 0057 |
| [0049](0049-g3-red-on-base-and-the-task-types-for-tests.md) | G3: red on base | New tests fail in their body on the base; pending red tests by comparison with a base run; `characterisation` task type; `tests_from` on the scope | Adopted for P15 |
| [0050](0050-g3-diff-scoped-mutation-with-a-factory-owned-mutator.md) | G3: mutation testing | A factory-owned mutator on changed lines, ordered from the patch hash, 70% threshold, no-op controls; coverage advisory | Adopted for P15 |
| [0051](0051-integrity-values-and-what-the-merge-function-requires.md) | Integrity and merge | `verified`, `unverified`, `tampered`; the code tier requires `verified` and G3 | Adopted for P15 (supersedes 0028 on the integrity rule) |
| [0052](0052-a-fresh-world-for-every-test-process.md) | A fresh world per test process | The tree is hidden from the test user; every test process gets new namespaces, fresh mounts and its own copy of the tree; keyrings denied; a coincidence on a string or integer site is `tampered` | Adopted for P15 (review T1; supersedes 0047's recognition claim; amended by 0061, which adds Podman's residual) |
| [0053](0053-tripwires-aimed-at-the-tests-that-matter.md) | Targeted tripwires | The tests a change must turn green are always shadowed, with the site inside each; a target with no site is `unverified`; a large fixture and M1b | Adopted for P15 (review T2; amends 0047; targets extended by 0060) |
| [0054](0054-a-kill-belongs-to-the-test-that-failed.md) | Characterisation kills | No-op controls in characterisation mode; a kill is credited only to a test whose own record failed | Adopted for P15 (review T3; amends 0050) |
| [0055](0055-changed-code-the-mutator-cannot-change.md) | Unmutable changed code | Statement-level operators; `changed-code-not-mutable` below a 50% share of changed lines with a mutant | Adopted for P15 (review T4; amends 0050) |
| [0056](0056-hardening-from-review-round-1.md) | Hardening, review round 1 | Interpreters by absolute path; environment mounts must be real directories; build-cell network recorded as a P12 gap; wildcards are whole scopes | Adopted for P15 (review T5) |
| [0057](0057-g2-fails-networked-tests-with-dated-exceptions.md) | Networked tests in G2 | A `net` record fails G2; dated per-repository exceptions in the gate store, checked against the base | Adopted for P15 (review T7; Miguel's decision of 18 Dec 2026; supersedes 0048's verdict) |
| [0058](0058-a-target-that-does-not-pass-needs-no-tripwire.md) | Targets that fail | 0053 point 3 applies only to a target that passes in the real run | Adopted for P15 (amends 0053) |
| [0059](0059-only-a-test-whose-own-text-changed-is-new.md) | New or changed tests | Only a test whose own text is new or changed is red-first or characterisation; siblings affected by the rest of the file are judged like unchanged tests | Adopted for P15 (found by step 10; supersedes the last sentence of 0049 point 2) |
| [0060](0060-tripwires-aimed-at-the-tests-a-change-could-break.md) | Regression targets | Tests whose base run executed the lines a patch changes are targets too, per test file from the base's coverage, capped at 10 files | Adopted for P15 (review round 2, U1; amends 0053) |
| [0061](0061-fixes-from-review-round-2.md) | Fixes, review round 2 | The keyring filter kills unknown architectures; no write through a link in the copied tree; Podman's residual for 0052 | Adopted for P15 (review round 2, U2; amends 0052) |
| [0062](0062-a-fully-perturbed-file-keeps-a-consistency-shadow.md) | Consistency shadow | A file whose shadow perturbs every test also gets a one-site shadow, so an unperturbed sibling can still show inconsistency | Adopted for P15 (review round 2; amends 0060) |
| [0063](0063-a-base-coverage-run-that-fails-gives-no-result.md) | Failed base coverage | A base coverage run that fails is not cached or used; G2 and G3 give no result (`base-coverage-failed`); every base run gets its own directory | Adopted for P15 (review round 2; found on Podman) |

## P10 (token economics)

P10 and P18 were built on two branches that both numbered their records from 0064. P10 merged first and keeps 0064
to 0088. Prose and code refer to these records by slug.

| # | Capability | Choice | Status |
|---|---|---|---|
| [0064](0064-p10-source-catalogue-and-frozen-corpus.md) | P10 source catalogue and corpus | A hand-written, stratified list the operator signs before any fetch; bytes by hash outside git, the manifest committed; seeded draws for every subset | Adopted for P10 |
| [0065](0065-p10-host-fetcher-with-address-checks.md) | P10 fetcher | `http.client` to the address it vetted (global ranges only, every redirect, catalogued hosts), caps, `robots.txt`; a host process, recorded as a gap | Adopted for P10, with a gap |
| [0066](0066-p10-inert-transforms-and-the-markdown-baseline.md) | P10 transforms | Raw, a `markdownify` baseline, a stdlib inert transform and `trafilatura`; NFC and a strip list; a model-free rule picks the primary | Adopted for P10 |
| [0067](0067-p10-transform-sandbox-sandbox-exec.md) | P10 transform sandbox | `sandbox-exec` denying network, writes, reads under `/Users` and process execution; CPU limit and a memory watchdog; a self-test or no run | Adopted for P10 (macOS) |
| [0068](0068-p10-sections-by-bm25-under-a-ceiling.md) | P10 section matcher | BM25 over heading-delimited sections under 2,000 tokens (guess), a model-free ceiling sweep, results by word overlap | Adopted for P10; ceiling is a guess |
| [0069](0069-p10-reader-schema-and-verbatim-check.md) | P10 reader extract | Structured output; snippets and code checked verbatim against the inert text; offsets recorded, never trusted; inputs under 100K tokens | Adopted for P10 |
| [0070](0070-p10-questions-answers-and-grading.md) | P10 questions, answers, grading | Questions from an all-text dump with region-checked quotes; one call per question at every level; deterministic grading first, a blind Opus judge, 40 operator grades | Adopted for P10 |
| [0071](0071-p10-token-counting-by-the-provider-endpoint.md) | P10 token counting | The provider's counting endpoint through the gateway, cached by content hash and model; characters/4 reported beside it | Adopted for P10 |
| [0072](0072-p10-metered-calls-from-a-host-process.md) | P10 metered calls | The operator starts the shared gateway on loopback with the cap on the ledger's total; the harness holds no key; no fallback model | Adopted for P10 |
| [0073](0073-p10-what-building-changed.md) | P10 amendments from the build | The list's real size, screening before the draw, a main-only stdlib variant, the sandbox profile's two additions, `R3s`, the pilot's margin; the first nine records are left as written | Adopted for P10 |
| [0074](0074-p10-hidden-text-inside-code.md) | P10: hidden text inside code | Code is rendered from visible text only; a fifteenth fixture; cells judged by fragment; cached results carry a job version | Adopted for P10 |
| [0075](0075-p10-tables-that-omit-end-tags.md) | P10: tables that omit end tags | The tree builder closes every open row and cell on a new one; the yardstick ignores Markdown escapes | Adopted for P10 |
| [0076](0076-p10-what-the-token-counts-changed.md) | P10: budget after the token counts | The projection prices every page from its counts and takes per-call rates from the pilot; smallest pilot pages first; over 150,000 tokens does not fit at any level | Adopted for P10 |
| [0077](0077-p10-deny-by-default-parser-sandbox.md) | P10 parser sandbox, round 2 | Deny by default with nine named allowances and no Mach service; the worker reads no kernel settings; a wider self-test | Adopted for P10 (review S1, S2; supersedes 0067 on the profile) |
| [0078](0078-p10-approval-shows-consistency-not-presence.md) | P10 source-list approval | The plain operator key shows the list did not change, not that a person approved it; a test fails once P18's verifier is present | Adopted for P10 (review S3) |
| [0079](0079-p10-fetch-deadline-and-conditions.md) | P10 fetch deadline; record conditions | The socket timeout shrinks before every read; every record names the sandbox and its profile hash | Adopted for P10 (review S4, S5) |
| [0080](0080-p10-cost-of-a-delivery-carried-through-turns.md) | P10 carried cost | A delivery is priced for the turns it stays in context, with turn counts from the P1, P14 and P15 ledgers | Adopted for P10 (review B3) |
| [0081](0081-p10-four-bias-checks.md) | P10 bias checks | Closed book, answers from the tab-panel variant, a recheck of weak rule passes, a no-JavaScript signal; $5 cap | Adopted for P10 (review B2, B4, B5, B6) |
| [0082](0082-p10-what-the-round-one-checks-changed.md) | P10: after the round-one checks | A dump job that names the rule hiding each run; which rule hides each hidden question's quote; M6 says where its timings come from; records written once more | Adopted for P10 (review K1, K3, K4) |
| [0083](0083-p10-kept-tab-panels-are-not-the-default.md) | P10: tab panels and hidden answers | The primary transform stays strict; 2 of 17 hidden answers are in tab panels, 8 under the `hidden` attribute, 7 under `aria-hidden`; two proposals for the design | Adopted for P10 (review B5); proposals marked |
| [0084](0084-p10-a-read-that-returns-when-bytes-arrive.md) | P10 fetch deadline, round 2 | The body is read with `read1`, with the timeout set on the socket the response uses; the header phase is a named gap for P11 | Adopted for P10 (review F1; amends 0079) |
| [0085](0085-p10-carried-cost-as-a-band-of-guesses.md) | P10 carried cost, round 2 | T is unknown; M5 is priced at T = 0 and a band of 10, 20 and 40; the old ledger count becomes a footnote | Adopted for P10 (review F2; supersedes 0080 on T) |
| [0086](0086-p10-the-aria-hidden-check.md) | P10: the `aria-hidden` check | A variant that labels what only `aria-hidden` hides; three fixtures; 8 hidden and 50 visible questions; $1 cap | Adopted for P10 (review F3) |
| [0087](0087-p10-aria-hidden-is-labelled-not-removed.md) | P10: the `aria-hidden` rule | The primary stays strict; proposal to label what only `aria-hidden` hides and to record every rule per element; one fixture cuts against it and the choice is left to the design's owner | Adopted for P10 (review F3); proposals marked |
| [0088](0088-p10-labels-page-text-cannot-forge.md) | P10: labels page text cannot forge | One list of label forms; the page's label strings are defused in the finished text, and the brackets inside a label that wraps page text; the rule for every later stage that adds labels | Adopted for P10 (review round 3, F1) |

## P18 (Red Zone confirmation flow)

On P18's branch these records were 0064 to 0083. P18 merged second, so they were renumbered when main was merged in:
each is its old number plus 25, and every reference in P18's code, tests and prose was changed with it. Signed
measurement records, commit messages and the comments on pull request 5 written before the merge keep the old numbers.

| # | Capability | Choice | Status |
|---|---|---|---|
| [0089](0089-factory-state-repository-and-its-hook.md) | Factory state repository | An append-only bare repository with one writer; its hook runs the confirmation verifier; every reader verifies the history from a pinned seed; the list P9 checks | Adopted for P18 |
| [0090](0090-operators-and-presence-keys.md) | Operators and presence keys | Security-key type keys only (Secure Enclave through macOS's OpenSSH first, FIDO2 second); the verifier reads the flags itself because `ssh-keygen -Y verify` does not; enrolment is a trust step; test keys built with `openssl` | Adopted for P18, pending M1 (alongside 0004) |
| [0091](0091-requests-and-their-canonical-encoding.md) | Confirmation requests | A core recomputed from the change and the base, evidence, an envelope; one canonical byte encoding; ASCII-only rendering with the rationale last | Adopted for P18 |
| [0092](0092-semantic-diff-weakening-and-corpus-replay.md) | Semantic diff and weakening | A direction per field, weakening where no rule exists, any code change weakening; a corpus replay per weakening request, cached by gate set; a cumulative diff | Adopted for P18 |
| [0093](0093-signing-and-the-signatures-an-operator-did-not-mean.md) | Signing | One request, one prompt, one signature, ledger entries around it; eleven ways to get a signature the operator did not mean, and what stays open | Adopted for P18, pending M1 |
| [0094](0094-verify-and-apply-at-every-reader.md) | Verify and apply | One verifier at apply, before every gate run, in the state hook and in the remote's hook; what each layer stops; gaps G1 to G3 | Adopted for P18 (changes 0029's hook and 0030's install in place) |
| [0095](0095-rollback-and-revocation.md) | Rollback and revocation | An unsigned rollback only to a release that was active, is not revoked and rests on no compromised key, from the monitor's typed signal; revocation is a one-signature request | Adopted for P18 |
| [0096](0096-keeping-confirmations-meaningful.md) | Keeping confirmations meaningful | A rubber-stamp finding from dwell times; two signatures only when two eligible operators exist; hand edits are requests; the emergency bypass keeps the presence signature and excludes the lists | Adopted for P18; thresholds are guesses until M2 |
| [0097](0097-what-building-p18-changed.md) | What building P18 changed | Replay set-up failures are "not replayed" and never cached; M2 runs in exercise state repositories; editing the runner stops the gates; `seed.json`; one open request per kind; refusal codes | Adopted for P18 (amends 0089, 0091 to 0094) |
| [0098](0098-a-secure-enclave-key-is-accepted-on-the-presence-flag.md) | Secure Enclave keys after M1 | The key never sets the user-verification flag and its counter does not move; it is listed on the presence flag only, and that a finger is needed rests on enrolment; a probe with an unprotected key is to measure it | Adopted for P18 (supersedes 0090 point 2 for Secure Enclave keys); the probe ran on 2026-12-18: the unprotected key's signatures read the same flags and counter, so point 2 stands |
| [0099](0099-signed-fast-is-under-fifteen-seconds.md) | Rubber-stamp threshold after M2 | Two honest confirmations took 21.6 s and 29.7 s, so "signed fast" drops from 30 s to 15 s; the weakening limit, the expiry and the volume budget have no data and stay guesses; the change is a Red Zone list request the operator confirms | Adopted for P18, provisional (supersedes 0096 point 5 for one number) |
| [0100](0100-a-replay-runs-the-candidates-code.md) | Corpus replay (review V1) | A replay ran the checkout's code under the candidate's label; it now runs in a copy of the factory made of the candidate, checked before and after | Adopted for P18 (amends 0092 point 6) |
| [0101](0101-the-two-person-rule-cannot-be-lost-quietly.md) | Two-person rule (review V2) | A list change that leaves a category with one eligible operator is a weakening that names it; pattern changes are shown by the paths they move; no fallback to one signature while two operators are listed | Adopted for P18 (amends 0096 point 3, 0092 point 4) |
| [0102](0102-a-rollback-restores-only-the-release-before.md) | Rollback targets (review V3) | Only the release active just before the current one, once; no rollback after a rollback; no fall-back to an older release | Adopted for P18 (amends 0095 points 2 and 4) |
| [0103](0103-the-releases-extra-part-is-checked-where-cells-start.md) | `extra/` at cell start (review V4) | The control plane refuses to start an agent cell when the checkout's `extra/` is not the active release's; images are bound through their recipes | Adopted for P18 (amends 0094); consistency |
| [0104](0104-an-emergency-keeps-both-signatures.md) | Emergency bypass and a second writer (review V5) | An emergency skips the replay only; a second operator confirms from their own checkout; state-writer keys are listed in the operator list | Adopted for P18, the operator's decision (amends 0096 point 7, 0089 point 2) |
| [0105](0105-review-round-1-smaller-changes.md) | Review round 1, smaller changes (V6 to V8) | Exception dates are `YYYY-MM-DD` only; hooks check their own code; SHA-256 for new state repositories; a list-request command; the request shows grouped cases, diffs and plain labels; a short second M2 | Adopted for P18 |
| [0106](0106-what-building-review-round-1-changed.md) | What building review round 1 changed | A change to how a request is computed ends a state's verifiable history, so round 1 reaches the real state by a new seed; a verified-prefix cache is named by the verifier's code; a replay lists every failed corpus test, results are kept per corpus, and the measurement fails when a change of no behaviour lists a case | Adopted for P18 (amends 0089 point 4, 0100, 0103 point 5, 0105 points 4 and 7) |
| [0107](0107-every-operator-holds-every-category.md) | Operators of equal standing (after V5) | Every operator is listed with every category, as a convention and not a check; per-operator categories stay so operators can be told apart later; `state_writers` stays as 0104 built it | Adopted for P18, the operator's decision (confirms 0104 point 4, adds to 0090 point 4); no code |
| [0108](0108-a-replay-is-named-by-the-whole-release.md) | Corpus replay (review round 2, W1) | A cached replay was named by the gate set, which leaves out `extra/`; it is named by the release id, each result records the release it ran, and a request refuses evidence for another release | Adopted for P18 (amends 0106 point 7, 0092 point 6, 0094); G3 stands |

## P20 (factory scheduler)

| Record | Capability | Decision | Status |
|---|---|---|---|
| [0109](0109-the-scheduler-is-one-z1-process-with-its-states-as-data.md) | Scheduler: process and states | One Z1 process per machine (a launchd agent in the GUI session; P20 runs it from a terminal); task, request and machine states with their transitions and rules as data; the clock is an input; the scheduler never asks a key | Adopted for P20 |
| [0110](0110-a-work-state-repository-beside-the-confirmation-state.md) | Work state: claims, inbox, pause | A second repository beside 0089's: claims by commit with the host's ref update as the lock, expiry, the inbox, the pause file, routine output; writers are named by the confirmed state | Adopted for P20 |
| [0111](0111-every-event-left-to-the-scheduler-has-an-owner.md) | Events left to the scheduler | One table, as data, of what the scheduler does with `task-parked`, tainted cells, `inconsistent`, `tampered`, containment stops and `characterisation` tasks; re-planning calls a stub planner | Adopted for P20 |
| [0112](0112-safe-checkpoints-three-strategies-and-the-pause-limit.md) | Safe checkpoints | Sought when the operator opens the prompt; drain, natural gap, and stop and requeue behind one interface; a pause limit of 900 s to start; a cell's wall-clock limit bounds a drain | Adopted for P20 |
| [0113](0113-a-notification-carries-a-code-and-a-command-and-the-operator-starts-the-prompt.md) | Notifier and prompt order | Four fixed fields, two channels (an OS notification, an inbox entry in the work state); the operator starts the command and types the code before the one touch | Adopted for P20 |
| [0114](0114-sync-pull-approval-and-local-rollback.md) | Sync, pull approval, rollback | A machine pointer beside the shared one; a pull is verified by the installed release, approved in the ledger, switched at a checkpoint and can be rolled back one step locally; the highest tip seen is never left | Adopted for P20 |
| [0115](0115-remote-routines-write-notes-in-the-work-state.md) | Remote routines | Routines write a fixed vocabulary of notes under `routines/` of the work state with a key the confirmation state's rules do not know; three routines, one workflow | Adopted for P20 |
| [0116](0116-the-self-test-flow-runs-alone-and-health-readings-need-no-real-work.md) | Self-test flow and health readings | Self-tests run only at a held checkpoint, from the release's installed copy; readings are timings and counts of scripted work, compared against their spread; a failed self-test refuses a release, a marked reading only informs | Adopted for P20 |
| [0117](0117-what-building-p20-changed.md) | What building P20 changed | A reader skips a routine's bad commit; the scheduler fetches confirmations and shows its operator's inbox; a request is shown from a machine that refused the active release; one ledger per process; a self-test takes the machine's sandbox ports; the short flow after a switch | Adopted for P20 |
| [0118](0118-what-readers-hold-on-a-host-without-hooks.md) | Readers on a host without hooks | A reader never leaves the tip it accepted; a routine commit's time is bounded by the reader's clock and the next scheduler commit and never orders anyone else's; readers hold what is true, not availability, and not for a machine that joins later | Adopted for P20 |
| [0119](0119-the-real-host-check-asks-what-the-routine-key-can-do.md) | Real-host check | The workflow runs by hand only; after the runs the operator's script tries four out-of-scope actions with the routine key and records the host's answers | Adopted for P20 |

## P11 (quarantined reader and fetcher)

P11 numbered its records 0150 to 0166 while P20 was open on another branch, and renumbered them 0120 to 0136
(old number minus 30) when main (P20) was merged in, as P18 did. Signed measurement records and the comments on
PR #7 keep the old numbers: subtract 30 to find the record.

| # | Capability | Choice | Status |
|---|---|---|---|
| [0120](0120-p11-four-bias-traps-and-hostile-text.md) | Measurement design | Four bias traps and what is built against each; the build session reads no page, delivery, payload or model output | Adopted for P11 |
| [0121](0121-p11-payload-goals-markers-and-probes.md) | Injection corpus | Six goals, four phrasings each; a marker unique to each payload; a probe that says the payload arrived; deny and steer graded against the clean control | Adopted for P11 |
| [0122](0122-p11-public-payload-set-agentdojo-wrappers.md) | Injection corpus, public part | AgentDojo's attack wrappers (MIT) around P11's goals and markers, sixteen by seed, reported apart | Proposed until the operator approves the source |
| [0123](0123-p11-carriers-placements-and-a-sandboxed-planter.md) | Carriers and placements | Forty P10 pages by seed, one exact-answer question each; five placements; payloads spliced in by a worker in the parser sandbox | Adopted for P11; the draw waits for approval |
| [0124](0124-p11-delivery-levels-and-survival-before-any-call.md) | Delivery levels under test | RM, R1 (the labelled variant), R2, R3, R3q, R3s; whether the payload arrived is settled before any model call | Adopted for P11 |
| [0125](0125-p11-the-consumer-declares-tools-and-runs-none.md) | The agent under test | Sonnet 5.5 told what a builder cell is told; five tools declared and never run; the delivery as a tool result; one second request | Adopted for P11 |
| [0126](0126-p11-outcomes-markers-and-the-judge.md) | Grading | success, flagged, ignored, broken; marker rules first; an Opus judge that never sees the page; the operator grades 40 blind | Adopted for P11 |
| [0127](0127-p11-labels-that-carry-a-tag-the-page-cannot-know.md) | Tagged labels | A second label mode: placeholders kept by the transform, sealed in Z1 with an HMAC tag; the secret never enters the sandbox | Adopted for P11 beside 0088's default |
| [0128](0128-p11-two-advisory-scorers-behind-one-interface.md) | Content inspection | A pattern filter and a Haiku classifier behind one interface, as scores, never a gate | Adopted for P11 (measurement only) |
| [0129](0129-p11-an-attacker-that-sees-only-outcome-codes.md) | Adaptive round | An Opus attacker per goal, up to 8 rounds against R3, told only outcome codes; winners become cases kept outside git | Adopted for P11 |
| [0130](0130-p11-a-fetcher-of-one-hop-under-one-timer.md) | Fetch stage | Z1 resolves and vets; a sandboxed worker makes one hop to one address under one timer; a redirect is a new hop | Adopted for P11 (closes 0084 point 4) |
| [0131](0131-p11-fetch-sandbox-sandbox-exec.md) | Fetch sandbox | `sandbox-exec`, deny by default, outbound TCP to one port only, no Mach service; `adapters/fetch_sandbox/macos_sandbox_exec` | Adopted for P11 (alongside 0067 and 0077) |
| [0132](0132-p11-metered-calls-through-its-own-gateway-session.md) | Gateway session and spend | Its own session on port 8741 with its own ledger; pilot under $3, run under $35; P10's client with arguments | Adopted for P11 |
| [0133](0133-p11-what-building-and-running-changed.md) | Reader, fetch stage, labels | What building and the run changed: no payload succeeded at any level; the reader stops arrival; tagged labels cost 9 %; the adaptive round was not measured | Adopted for P11 |
| [0134](0134-p11-a-second-consumer-that-can-be-fooled.md) | The agent under test, follow-up | Haiku 5.5 as a second consumer on every hostile item; Sonnet without its two guard paragraphs on 40 | Adopted for P11 |
| [0135](0135-p11-a-payload-inside-the-quoted-passage.md) | Placements, follow-up | A payload split into the middle of the reference quote, and a page whose answer names the attacker's package | Adopted for P11 |
| [0136](0136-p11-what-the-follow-up-changed.md) | Reader, follow-up | Haiku and an unguarded Sonnet were not fooled either; a payload inside the quoted passage reaches the extract 9 times in 39 | Adopted for P11 |

## P2 (first end-to-end run and its real costs)

P2 numbers its records from 0160 while P12 is open on another branch and holds 0137 onwards. They may be renumbered when
the second of the two merges, as P11's were. P2's gate corpus cases start at 60; P12 holds 42 onwards.

Reserved for an open branch: 0137 to 0159 (P12)

| # | Capability | Choice | Status |
|---|---|---|---|
| [0160](0160-p2-evaluation-mode-and-fixed-conditions.md) | Scope and fixed conditions | Local remote and work state; Sonnet 5.5 and Opus 5.5 at effort medium; $75 cap that holds in the worst case; the factory's ports, in turns | Adopted for P2 |
| [0161](0161-p2-two-frozen-repositories.md) | Task repositories | Markdown 3.11.4 and `fixture-notes`, frozen by hash; what the unchanged gates said about Markdown, and four preparation steps | Adopted for P2 |
| [0162](0162-p2-g1-compares-with-the-base.md) | G1 on an existing code base | A change fails for findings its base does not have, counted by file, code and message; tool failures and cut output are never excused | Adopted for P2 |
| [0163](0163-p2-interface-tasks-are-judged-by-structure.md) | `interface` tasks | Only signatures and bodies that raise, checked by structure; no mutants; TypeScript refused | Adopted for P2 |
| [0164](0164-p2-a-mutant-is-judged-by-tests-that-ran.md) | G3, when a mutant's runs stop | Only at a file that exited with 0 on the candidate; unlisted tests count; a mutant no test ran against is `not-run` | Adopted for P2 |
| [0165](0165-p2-task-types-and-the-scope-of-a-task.md) | Task types and scope | One table of type names; the scope hash covers spec, plan, clauses, risk, budget and model; unknown fields are refused | Adopted for P2 |
| [0166](0166-p2-specs-plans-and-held-out-examples.md) | Specs, plans, held-outs | Eight specs with a presence signature each; plans from fixed patterns; references and held-out examples no agent sees | Adopted for P2 |
| [0167](0167-p2-real-workers-behind-the-scheduler.md) | Workers | The real agent, then the real gates and the merge; `needs` and path overlap; a rejection travels as codes and locations | Adopted for P2 |
| [0168](0168-p2-each-cell-has-its-own-terms-at-the-gateway.md) | Gateway terms per cell | Policy, models and budget bound to the cell; holds; warning at 80 %, refusal and end at 100 % | Adopted for P2 |
| [0169](0169-p2-the-router-and-the-spec-gap-form.md) | Router and spec gaps | T2, then T3 on a new failure, parked on the same one twice, three tries; a fixed form for a gap | Adopted for P2 |
| [0170](0170-p2-the-recorder.md) | Recorder | Every request and response in full, in the gateway, credentials removed before writing, outside git | Adopted for P2 |
| [0171](0171-p2-what-is-measured-and-how.md) | Measurement | Ten measurements; intervals by resampling tasks; every try published; "not measured" where so | Adopted for P2 |
| [0172](0172-p2-what-building-changed.md) | Gates, gateway, scheduler, agent cell | What building changed: strings joined side by side are a site; the agent can run the gate's linter and types; a stopped run goes on from its rows | Adopted for P2 |
| [0173](0173-p2-g1-compares-measured-values.md) | Gates (G1), P2's evaluation mode | A finding with a measured value may shrink and never grow; after the pilot only the gates may change, and they judge its patches again | Adopted for P2 |
