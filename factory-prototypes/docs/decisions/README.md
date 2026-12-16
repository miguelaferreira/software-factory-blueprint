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
