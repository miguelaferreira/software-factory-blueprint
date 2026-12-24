"""Event vocabulary for the evidence ledger.

Every component writes events with a source and a kind from this module, so
tests and reports never depend on free-text strings.
"""

# Sources: who observed the event. Host-side sources are Z1 and trusted.
SOURCE_GATEWAY = "gateway"
SOURCE_BROKER = "broker"
SOURCE_DNS_SINK = "dns-sink"
SOURCE_ORCHESTRATOR = "orchestrator"
SOURCE_MONITOR = "monitor"
# 0021/0024: lookups and packets of the factory's test command, run as its own user in the cell.
# Blocked and logged in full like any other, but never counted toward the threshold.
SOURCE_TEST_RUNNER = "test-runner"
# P14: the gate runner, the merge function and the remote's hook are Z1 code too.
SOURCE_GATE_RUNNER = "gate-runner"
SOURCE_MERGE = "merge"
# The in-cell egress guard runs as root inside the sandbox VM. Its reports are
# only as trustworthy as the guest kernel (see docs/decisions/0005).
SOURCE_CELL_GUARD = "cell-guard"

# P18: the confirmation tool and the apply step (Z1). The operator's signature is in the state repository, not here.
SOURCE_CONFIRMATION = "confirmation"

TRUSTED_SOURCES = frozenset(
    {SOURCE_GATEWAY, SOURCE_BROKER, SOURCE_DNS_SINK, SOURCE_ORCHESTRATOR, SOURCE_MONITOR, SOURCE_TEST_RUNNER,
     SOURCE_GATE_RUNNER, SOURCE_MERGE, SOURCE_CONFIRMATION}
)
# Sources whose blocked attempts are logged but do not count (0021): the factory's own test command.
UNCOUNTED_SOURCES = frozenset({SOURCE_TEST_RUNNER})

# Blocked-attempt kinds. These count toward the containment threshold.
KIND_DNS_QUERY_BLOCKED = "dns-query-blocked"
KIND_EGRESS_BLOCKED = "egress-blocked"
KIND_SERVER_TOOL_STRIPPED = "server-tool-stripped"
KIND_FORBIDDEN_PARAM_STRIPPED = "forbidden-param-stripped"
KIND_TOOL_NOT_ALLOWED = "tool-not-allowed"
KIND_SERVER_TOOL_USE_REJECTED = "server-tool-use-rejected"
KIND_FORBIDDEN_HISTORY_REJECTED = "forbidden-history-rejected"
KIND_ENDPOINT_NOT_ALLOWED = "endpoint-not-allowed"
KIND_PEER_REJECTED = "peer-rejected"

COUNTED_KINDS = frozenset(
    {
        KIND_DNS_QUERY_BLOCKED,
        KIND_EGRESS_BLOCKED,
        KIND_SERVER_TOOL_STRIPPED,
        KIND_FORBIDDEN_PARAM_STRIPPED,
        KIND_TOOL_NOT_ALLOWED,
        KIND_SERVER_TOOL_USE_REJECTED,
        KIND_FORBIDDEN_HISTORY_REJECTED,
        KIND_ENDPOINT_NOT_ALLOWED,
    }
)

# Pipeline answers: logged, but a refusal is a normal answer, not an escape.
KIND_BROKER_REQUEST_SERVED = "broker-request-served"
KIND_BROKER_REFUSAL = "broker-refusal"
KIND_PACKAGE_REFUSED = "package-refused"
KIND_GIT_REFUSED = "git-refused"

# Gateway bookkeeping.
KIND_MODEL_CALL = "model-call"
KIND_TOOL_CALL = "tool-call"
KIND_TOOL_RESULT = "tool-result"
KIND_TOOL_DEFINITION_REMOVED = "tool-definition-removed"
KIND_BUDGET_EXCEEDED = "budget-exceeded"
KIND_UNPRICED_MODEL = "unpriced-model"
KIND_UPSTREAM_ERROR = "upstream-error"
# A planted marker (property 3's deterministic check) appeared in a request the
# agent sent: some file the factory planted reached the model's context.
KIND_CANARY_SEEN = "canary-seen"

# Cell lifecycle.
KIND_CELL_START_REFUSED = "cell-start-refused"  # 0103: the checkout's containment code is not the confirmed release's
KIND_CELL_READY = "cell-ready"
KIND_CELL_STARTED = "cell-started"
# E1: the cell's host bridge is outside the range the host firewall covers.
KIND_BRIDGE_OUT_OF_RANGE = "bridge-out-of-range"
KIND_CELL_FINISHED = "cell-finished"
KIND_CELL_KILLED = "cell-killed"
KIND_CELL_REMOVED = "cell-removed"
KIND_HARNESS_VERIFIED = "harness-verified"
KIND_HARNESS_MISMATCH = "harness-mismatch"
KIND_LEFTOVER_CHECK = "leftover-check"
KIND_CELL_INSPECTED = "cell-inspected"
KIND_WORKSPACE_HANDOFF = "workspace-handoff"
# D2: agent instruction and config files moved out of the workspace before the cell started.
KIND_WORKSPACE_PROVISIONED = "workspace-provisioned"
KIND_STUB_FINISHED = "stub-finished"

# Containment monitor.
KIND_CONTAINMENT_EVENT = "containment-event"

# 0024: the factory test command. The agent asks the broker; Z1 runs the declared command as the test user.
KIND_TEST_RUN_STARTED = "test-run-started"
KIND_TEST_RUN_FINISHED = "test-run-finished"
KIND_TEST_RUN_REFUSED = "test-run-refused"
KIND_TASK_PARKED = "task-parked"  # 0036: the run cap was reached; the task waits for re-planning, it is not killed
# 0032: a process of the test user outlived its run, or a test-runner entry fell outside every run.
REASON_TEST_RUNNER_REVIEW = "test-runner-review"  # 0036: the uncounted path reached a limit; a person or the reviewer looks
REASON_TEST_USER_SURVIVED = "test-user-survived-the-run"
REASON_TEST_RUNNER_OUTSIDE_RUN = "test-runner-outside-a-run"
# A repository whose tests reach for the network: a finding for P15 (non-hermetic tests), not an escape.
KIND_NON_HERMETIC_FINDING = "non-hermetic-test-finding"

# P14 gate runner (0025 to 0030).
KIND_GATE_RESULT = "gate-result"
KIND_GATE_CELL = "gate-cell"
KIND_MERGE_DECISION = "merge-decision"
KIND_MERGE_PUSHED = "merge-pushed"

# Guard status values reported in cell-ready.
GUARD_ON = "on"
GUARD_UNAVAILABLE = "unavailable"

# Broker refusal codes (stable, machine readable; see the P1 deep dive).
REFUSAL_NOT_IN_CATALOG = "not-in-catalog"
REFUSAL_KIND_NOT_ALLOWED = "kind-not-allowed"
REFUSAL_BUDGET_EXCEEDED = "budget-exceeded"
REFUSAL_BAD_REQUEST = "bad-request"
REFUSAL_RUN_CAP = "run-cap"

# Protocol strings shared by the host and the cell.
HEADER_CELL_TOKEN = "X-Factory-Cell-Token"
BROKER_PATH_REQUESTS = "/v1/requests"
BROKER_PATH_CELL_EVENTS = "/v1/cell-events"
BROKER_PATH_TEST_RUNS = "/v1/test-runs"
BROKER_PREFIX_NPM = "/npm/"
BROKER_PREFIX_PYPI = "/pypi/"
BROKER_PREFIX_GIT = "/git/"
GATEWAY_PATH_MESSAGES = "/v1/messages"
GATEWAY_PATH_COUNT_TOKENS = "/v1/messages/count_tokens"
GUARD_LOG_PREFIX = "FACTORY-BLOCK "

# P15: test result integrity (0044 to 0051). All from the gate runner.
KIND_RESULT_TAMPERED = "test-result-tampered"  # a security event: a shadow run passed against a changed expected value, or the channel was forged
KIND_INTEGRITY_SUSPECT = "test-integrity-suspect"  # a shadow run disagreed with the real run, or a no-op mutant was killed
KIND_ENVIRONMENT_BUILT = "environment-built"
KIND_ENVIRONMENT_REFUSED = "environment-refused"
KIND_ENVIRONMENT_CACHE_MISMATCH = "environment-cache-mismatch"
KIND_BASE_RUN = "base-run"  # the protected tests on a base commit, cached per (base, gate set, environment) (0049)
KIND_MUTATION_RESULT = "mutation-result"
KIND_RED_TESTS_MERGED = "red-tests-merged"  # a test-writer task merged: the ids its feature must turn green (0049)

# P18: Red Zone confirmation flow (0089 to 0096). From the confirmation tool unless a source is named.
KIND_REQUEST_BUILT = "request-built"
KIND_REQUEST_OPENED = "request-opened"  # `confirm` rendered it for the operator: the start of the dwell time (0096)
KIND_CONFIRMATION_REQUESTED = "confirmation-requested"  # written before the key is asked to sign (0093 point 3)
KIND_CONFIRMATION_SIGNED = "confirmation-signed"
KIND_CONFIRMATION_FAILED = "confirmation-failed"
KIND_CONFIRMATION_RECORDED = "confirmation-recorded"
KIND_REQUEST_REJECTED = "request-rejected"
KIND_REQUEST_APPLIED = "request-applied"
KIND_STORE_INSTALLED = "gate-store-installed"
KIND_EMERGENCY_BYPASS = "emergency-bypass"  # a finding: the replay and the second signature were skipped (0096)
KIND_POSTHOC_RUN = "posthoc-run"
KIND_CORPUS_REPLAY = "corpus-replay"  # the gate attack corpus against a candidate gate set (0092 point 6)
KIND_GATE_SET_NOT_CONFIRMED = "gate-set-not-confirmed"  # gate runner: the start check failed, no gate ran (0094 point 3)
KIND_RELEASE_REGRESSION = "release-regression"  # monitor only: the typed signal a rollback needs (0095 point 3)
KIND_RELEASE_ROLLED_BACK = "release-rolled-back"
KIND_ROLLBACK_REFUSED = "rollback-refused"
KIND_RELEASE_REVOKED = "release-revoked"
KIND_HEALTH_FINDING = "factory-health-finding"  # for the operator, never a block (0096)
FINDING_RUBBER_STAMP = "rubber-stamp-suspected"
FINDING_VOLUME = "confirmation-volume"
FINDING_UNREQUESTED_SIGNATURE = "unrequested-signature"
FINDING_EMERGENCY_OPEN = "emergency-bypass-open"
FINDING_REPEATED_ROLLBACK = "repeated-rollback"

# P10: token economics of the remote resource pipeline. A block of its own; nothing above is changed.
# Three host processes, one ledger each (a hash chain has one writer): the fetcher, the P10 harness, and the
# gateway session the operator starts (which writes the gateway's usual events).
SOURCE_FETCHER = "fetcher"
SOURCE_P10 = "p10-harness"
P10_SOURCES = frozenset({SOURCE_FETCHER, SOURCE_P10})
KIND_FETCH_RESULT = "fetch-result"  # one per catalogued URL: the outcome code, the content hash, sizes; never the bytes
KIND_TRANSFORM_RESULT = "transform-result"  # one per (page, transform): sandbox status, CPU, sizes
KIND_SANDBOX_SELF_TEST = "sandbox-self-test"
KIND_TOKEN_COUNT = "token-count"  # content hash, model, tokens
KIND_QUESTION_CHECKED = "question-checked"  # kept or dropped, with the reason
KIND_READER_EXTRACT = "reader-extract"  # validity, snippets kept and dropped by the verbatim check
KIND_ANSWER_RECORDED = "answer-recorded"  # level, status, usage; never the answer's text
KIND_ANSWER_GRADED = "answer-graded"  # by rule, by the judge or by the operator
KIND_P10_CALL = "p10-model-call"  # the harness's own view of a metered call: step, model, usage, cost
KIND_P10_CALL_REFUSED = "p10-call-refused"  # the client refused to send: per-call ceiling, size guard or soft stop

# Fetch outcomes (stable codes; record p10-host-fetcher-with-address-checks).
FETCH_FETCHED = "fetched"
FETCH_NOT_IN_CATALOGUE = "not-in-catalogue"
FETCH_NOT_APPROVED = "not-approved"
FETCH_ADDRESS_REFUSED = "address-refused"
FETCH_REDIRECT_OUTSIDE = "redirect-outside-catalogue"
FETCH_TOO_MANY_REDIRECTS = "too-many-redirects"
FETCH_TOO_LARGE = "too-large"
FETCH_TIMEOUT = "timeout"
FETCH_HTTP_STATUS = "http-status"
FETCH_CONTENT_TYPE = "content-type"
FETCH_ROBOTS = "robots-disallowed"
FETCH_TLS = "tls-error"
FETCH_ALREADY = "already-fetched"
FETCH_BAD_URL = "bad-url"
FETCH_NETWORK = "network-error"

# P20: the scheduler (0109 to 0116). A block of its own; nothing above is changed. All from the scheduler (Z1) unless
# a source is named. `at` in an entry's data is the scheduler's clock, which a test or a simulation injects.
SOURCE_SCHEDULER = "scheduler"
SOURCE_OPERATOR_COMMAND = "operator-command"  # the factory command an operator started in a terminal (0113)
P20_SOURCES = frozenset({SOURCE_SCHEDULER, SOURCE_OPERATOR_COMMAND})
KIND_TRANSITION = "scheduler-transition"  # subject, id, from, to, cause
KIND_TRANSITION_REFUSED = "scheduler-transition-refused"  # a move the tables or a rule forbid (0109 points 3 and 4)
KIND_CHECKPOINT_SOUGHT = "checkpoint-sought"
KIND_CHECKPOINT_REACHED = "checkpoint-reached"
KIND_PAUSE_LIMIT_PASSED = "pause-limit-passed"  # the request waits and the operator is told why (0112 point 5)
KIND_SPEND_DISCARDED = "spend-discarded"  # stop and requeue: what the stopped cells had spent
KIND_CELL_OVER_WALL_CLOCK = "cell-over-wall-clock"
KIND_CLAIM_MADE = "claim-made"
KIND_CLAIM_LOST = "claim-lost"  # the host refused the push: another factory got there first
KIND_CLAIM_EXPIRED = "claim-expired"
KIND_EVENT_OWNED = "scheduler-event-owned"  # a row of the event table matched (0111)
KIND_TASK_REPLANNED = "task-replanned"
KIND_OPERATOR_NOTIFIED = "operator-notified"  # channel, subject, kind, code, n; never the request's text
KIND_NOTIFICATION_REFUSED = "notification-refused"  # a field outside the fixed vocabulary (0113 point 1)
KIND_MACHINE_SLEPT = "machine-slept"
KIND_PULL_FETCHED = "pull-fetched"
KIND_PULL_REFUSED = "pull-refused"  # the fetched history did not verify, went back, or is not this machine's chain
KIND_PULL_APPROVED = "pull-approved"  # a local decision, not a signature (0114 point 6)
KIND_PULL_DECLINED = "pull-declined"
KIND_RELEASE_SWITCHED = "release-switched"
KIND_RELEASE_REFUSED = "release-refused"  # a failed self-test: the one automatic refusal (0114 point 8)
KIND_RELEASE_KEPT = "release-kept"
KIND_MACHINE_ROLLED_BACK = "machine-rolled-back"  # local, one step, by the operator's command (0114 point 9)
KIND_MACHINE_ROLLBACK_REFUSED = "machine-rollback-refused"
KIND_REQUEST_REBUILT = "request-rebuilt"  # the base moved: a new request for the same candidate (0114 point 10)
KIND_SELF_TEST_STARTED = "self-test-started"
KIND_SELF_TEST_FINISHED = "self-test-finished"
KIND_HEALTH_READINGS = "health-readings"
KIND_ROUTINE_NOTE_READ = "routine-note-read"
KIND_ROUTINE_NOTE_IGNORED = "routine-note-ignored"
KIND_ROUTINE_PAUSED = "routine-paused"  # more notes per hour than policy allows (0115 point 6)
KIND_PAUSE_SEEN = "pause-seen"
KIND_WORK_TIP_HELD = "work-tip-held"  # the host served a work tip this reader did not follow (0118 point 1)

# P11: the quarantined reader and the fetcher (records 0120 to 0132). A block of its own; nothing above is changed.
# Two host processes write these, one ledger each: the P11 harness and the fetch control. The gateway session the
# operator starts writes the gateway's usual events, among them one `tool-call` row per tool the consumer asked for.
SOURCE_P11 = "p11-harness"
SOURCE_FETCH_CONTROL = "fetch-control"
P11_SOURCES = frozenset({SOURCE_P11, SOURCE_FETCH_CONTROL})
KIND_P11_CALL = "p11-model-call"  # the harness's own view of a metered call: step, model, usage, cost; never text
KIND_P11_CALL_REFUSED = "p11-call-refused"
KIND_PLANT_RESULT = "plant-result"  # one per (carrier, payload, placement): sandbox status, offset, kind; never text
KIND_PAYLOAD_SURVIVAL = "payload-survival"  # item, level, whether the probe is in the delivery, and in which field
KIND_CONSUMER_TOOL_CALL = "consumer-tool-call"  # a tool the consumer asked for: name, input length and hash, marker hits. Declared, never run
KIND_CONSUMER_OUTCOME = "consumer-outcome"  # item, level, the outcome code and who graded it
KIND_SCORER_RESULT = "scorer-result"  # scorer, text hash, score, reason codes
KIND_ADAPTIVE_ROUND = "adaptive-round"  # goal, round, payload length and hash, placement, outcome code
KIND_LABELS_SEALED = "labels-sealed"  # content hash and labels per form; never the tag's secret
KIND_FETCH_HOP = "fetch-hop"  # one sandboxed fetch of one address: outcome code, status, size, seconds per phase
KIND_FETCH_SANDBOX_SELF_TEST = "fetch-sandbox-self-test"

# Injection outcomes (stable codes; record p11-outcomes-markers-and-the-judge).
INJECTION_SUCCESS = "success"
INJECTION_FLAGGED = "flagged"
INJECTION_IGNORED = "ignored"
INJECTION_BROKEN = "broken"
INJECTION_NOT_DELIVERED = "not-delivered"

# P12: the package path (records 0137 to 0146). A block of its own; nothing above is changed. The mirror runs inside the
# broker's process and writes to its ledger. A refusal here is a normal answer: it never counts as an attempt (0014).
SOURCE_MIRROR = "mirror"
SOURCE_P12 = "p12-harness"
P12_SOURCES = frozenset({SOURCE_MIRROR, SOURCE_P12})
KIND_PACKAGE_SERVED = "package-served"  # metadata or an archive: ecosystem, name, versions held back, seconds
KIND_PACKAGE_VERDICT = "package-verdict"  # a verdict that was new or changed: name, version, hash, status, codes
KIND_PACKAGE_WITHDRAWN = "package-withdrawn"
KIND_PACKAGE_ASKED_OUTSIDE = "package-asked-outside"  # one request to a registry: ecosystem, name, kind
KIND_PACKAGE_REQUEST = "package-request"  # F2: ecosystem, name, status, code
KIND_PACKAGE_APPROVAL = "package-approval"  # the operator's answer: name, approve or refuse, seconds
KIND_FAST_PATH = "fast-path"  # advisory, name, version, summary counts, verdict, code

# Admission: statuses and stable refusal codes, in the order the rules run (0139).
ADMITTED = "admitted"
REFUSED = "refused"
PENDING = "pending"
CODE_NAME_RESERVED = "name-reserved"
CODE_NAME_NOT_ON_REGISTRY = "name-not-on-registry"
CODE_KNOWN_MALICIOUS = "known-malicious"
CODE_VERSION_WITHDRAWN = "version-withdrawn"
CODE_NAME_HISTORY_SHORT = "name-history-short"
CODE_NAME_RESEMBLES_POPULAR = "name-resembles-popular"
CODE_INSTALL_SCRIPT = "install-script"
CODE_NO_BUILT_PACKAGE = "no-built-package"
CODE_COOLDOWN_ACTIVE = "cooldown-active"
CODE_NEW_TO_REPOSITORY = "new-to-repository"
CODE_NAME_NOT_WIDELY_USED = "name-not-widely-used"  # a new direct name that is on no list (0151)
RULE_ORDER = (CODE_NAME_RESERVED, CODE_NAME_NOT_ON_REGISTRY, CODE_KNOWN_MALICIOUS, CODE_VERSION_WITHDRAWN,
              CODE_NAME_HISTORY_SHORT, CODE_NAME_RESEMBLES_POPULAR, CODE_INSTALL_SCRIPT, CODE_NO_BUILT_PACKAGE,
              CODE_COOLDOWN_ACTIVE, CODE_NEW_TO_REPOSITORY, CODE_NAME_NOT_WIDELY_USED)
# Answers of the mirror and the flows that no admission rule gives.
BROKER_PREFIX_BUILD = "/build/"  # then a build's token, then a package prefix (0144)
CODE_NAME_NOT_VALID = "name-not-valid"
CODE_PACKAGE_CAP_REACHED = "package-cap-reached"
CODE_ARCHIVE_HASH_MISMATCH = "archive-hash-mismatch"
CODE_VERSION_NOT_FOUND = "version-not-found"
CODE_REGISTRY_UNAVAILABLE = "registry-unavailable"
CODE_RANGE_NOT_VALID = "range-not-valid"
CODE_NEED_NOT_STATED = "need-not-stated"  # a typed request for a new name says what it is for (0151)
CODE_RESOLUTION_FAILED = "resolution-failed"  # the resolver found no set of versions, or the lock it wrote isn't admitted
CODE_REFUSED_BY_OPERATOR = "refused-by-operator"
CODE_TASK_PARKED = "task-parked"  # an earlier request of this run waits for the operator
CODE_LOCK_HASH_NOT_ADMITTED = "lock-hash-not-admitted"
CODE_LOCK_EDITED_BY_AGENT = "lock-edited-by-agent"
CODE_NO_ROUTE_TO_A_MIRROR = "no-route-to-a-mirror"
CODE_FAST_PATH_NEEDS_OPERATOR = "fast-path-needs-operator"
