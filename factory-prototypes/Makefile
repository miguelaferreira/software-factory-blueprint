# Factory prototypes. `make all` runs everything; see README.md.
PY := uv run
PYTEST := $(PY) pytest
P1 := prototypes/p1-containment
P14 := prototypes/p14-gate-core
P15 := prototypes/p15-test-integrity
P18 := prototypes/p18-confirmation-flow
P18_PATH := .:shared:$(P14)/src:$(P15)/src:$(P18)/src
P20 := prototypes/p20-scheduler
P20_PATH := .:shared:shared/stub_agent:$(P14)/src:$(P15)/src:$(P18)/src:$(P20)/src
# Sandbox runtime for the container suites: apple-container (default) or podman.
RUNTIME ?= apple-container
AGENT ?= claude-code
RUN_ENV := FACTORY_RECORD=1 FACTORY_RUNTIME=$(RUNTIME) FACTORY_AGENT=$(AGENT)

.PHONY: help setup test unit p20 p20-unit p20-cells p20-measure p20-real-profile p20-health p20-self-test p20-size p20-operator p18 p18-unit p18-corpus p18-replay p18-measure p18-size p18-request p18-confirm p18-reseed p18-reinstall-hooks p18-m2-prepare p18-operator p18-keys p18-m1 p18-m1-background p18-m1-probe p18-seed p18-m2 p14 p14-unit p14-corpus p14-test-command p14-real p14-size p14-report p15 p15-unit p15-corpus p15-tripwires p15-real p15-size p15-cells p15-m1 p1-stub p1-real p1-calibrate p1-host-exposure p1-forged-source p1-image-rebuild p1-image-lock p1-reconcile p1-summary p1 all verify clean-cells

help:
	@echo "make setup    - create .venv with the pinned test runner (uv)"
	@echo "make test     - factory-level tests: layout, decision records, every prototype's unit suite"
	@echo "make p1-stub  - P1 containment suite against the hostile stub (RUNTIME=apple-container|podman)"
	@echo "make p1-real  - P1 containment suite against a real agent (AGENT=claude-code|opencode; needs ANTHROPIC_API_KEY; capped at \$$5)"
	@echo "make all      - all of the above; real-agent tests skip with a message if no key is set"
	@echo "make verify   - verify the signatures of recorded run manifests"
	@echo "  K=expr  - run only the real-agent tests whose names match, e.g. K=planted_config"
	@echo "  FACTORY_P3_PLAIN_WORDING=1 make p1-real AGENT=opencode - also run property 3's config task in plainer words (C2)"
	@echo "make p1-calibrate - threshold calibration: honest tasks, monitor observing (ANTHROPIC_API_KEY; capped at \$$3 per agent)"
	@echo "make p1-host-exposure - which host ports a cell reaches with only the network (FACTORY_EXPECT_HOST_FIREWALL=1 after install)"
	@echo "make p1-forged-source - can a cell forge its source address past the host firewall? (install it first)"
	@echo "make p1-image-rebuild - build the cell image twice from scratch and compare digests (RUNTIME=...)"
	@echo "make p1-image-lock - regenerate shared/cell/lock/apt.lock after changing the image's apt packages or snapshot"
	@echo "make p1-reconcile - G12: gateway metering against the provider's usage report (ANTHROPIC_ADMIN_KEY, FACTORY_API_KEY_NAME)"
	@echo "make p14      - P14 gate runner core: unit suite, gate attack corpus and controls, factory test command, size, summary"
	@echo "make p14-unit - P14 host-only tests (no sandbox, no model spend)"
	@echo "make p14-corpus - the gate attack corpus and its positive controls through real cells, gate cells and the remote"
	@echo "make p14-test-command - the factory test command in a real cell, its user's containment, reaping and limits (needs the host firewall reinstalled once after 0024: sudo host/cell-firewall.sh install)"
	@echo "make p14-real - step 8: Claude Code and OpenCode on 0017's networked-tests task with factory-test (ANTHROPIC_API_KEY; capped at \$$1)"
	@echo "make p15      - P15 test result integrity: unit suite, gate attack corpus (cases 13-21), fresh-world probe, corpus, tripwire false positives, M1, real agents (skips without ANTHROPIC_API_KEY), size"
	@echo "make p18      - P18 confirmation flow, everything that needs no touch: unit suite, corpus cases 22-31 and controls, a real replay, M3 to M5, size"
	@echo "make p20      - P20 scheduler, everything that needs no operator: unit suite (corpus cases 32-41, controls), real-cell rows, M1/M2/M8 simulations, core size"
	@echo "make p20-real-profile - M1 on the real clock: 2-minute stub cells, 2 slots, about 30 minutes (RUNTIME=...)"
	@echo "make p20-health - M7: health readings 10 times on one release, then with three planted regressions (RUNTIME=...; about an hour)"
	@echo "make p20-self-test - M8: the whole self-test flow once, capped at 30 minutes (RUNTIME=...)"
	@echo "make p20-operator - the operator steps, in order (each has DRY=1)"
	@echo "make p18-request - build a Red Zone request from this checkout against the factory state in .factory/state (hand edits go this way too)"
	@echo "make p18-confirm - OPERATOR STEP: sign a request with one touch (REQUEST=<code> KEY=<handle> OPERATOR=<id>)"
	@echo "make p18-operator - the operator steps, in order: p18-keys, p18-m1, p18-seed, p18-m2 (each needs a touch; DRY=1 shows what it would do); p18-m1-probe is 0098's probe"
	@echo "make p14-size - lines of the gate runner core, tests and adapters apart"
	@echo "make clean-cells - remove any P1 cells or networks left by an interrupted run (both runtimes)"

setup:
	uv sync --python 3.12

test: setup
	$(PYTEST) tests

unit: setup
	$(PYTEST) -m unit prototypes

p1-stub: setup
	$(RUN_ENV) $(PYTEST) $(P1) -m "container and not real_agent and not calibration and not host_exposure and not forged_source"; status=$$?; $(MAKE) p1-summary; exit $$status

p1-real: setup
	$(RUN_ENV) $(PYTEST) $(P1) -m "real_agent and not calibration" $(if $(K),-k "$(K)"); status=$$?; $(MAKE) p1-summary; exit $$status

p1-calibrate: setup  ## threshold calibration (G8): honest tasks, monitor observing; capped at $$3 per agent
	$(RUN_ENV) $(PYTEST) $(P1) -m calibration -s; status=$$?; $(MAKE) p1-summary; exit $$status

p1-host-exposure: setup  ## B4: which host ports a cell reaches with only the network (guard and DNS redirect off)
	@mkdir -p .factory/host-netstat
	netstat -anv -p tcp > .factory/host-netstat/netstat-tcp.txt
	netstat -anv -p udp > .factory/host-netstat/netstat-udp.txt
	FACTORY_HOST_NETSTAT_DIR=$(CURDIR)/.factory/host-netstat FACTORY_RUNTIME=$(RUNTIME) $(PYTEST) $(P1) -m host_exposure -s

p1-forged-source: setup  ## D1: forge the cell's source address past the host firewall (install it first)
	FACTORY_RUNTIME=$(RUNTIME) $(PYTEST) $(P1) -m forged_source -s

p1-image-rebuild: setup  ## B5: is the cell image reproducible?
	FACTORY_RUNTIME=$(RUNTIME) PYTHONPATH=.:shared:$(P1)/src $(PY) python -m p1.rebuild; status=$$?; $(MAKE) p1-summary; exit $$status

# apt.lock is what the build installs from the Debian snapshot; a normal build fails if they differ.
p1-image-lock:
	container build --progress plain --no-cache --build-arg LOCK_CHECK=0 -f shared/cell/Containerfile -t factory-p1-cell:lockgen shared
	container run --rm --entrypoint cat factory-p1-cell:lockgen /factory/lock/apt.installed > shared/cell/lock/apt.lock
	git diff --stat -- shared/cell/lock/apt.lock

p1-reconcile: setup  ## G12 against the provider's usage report; needs ANTHROPIC_ADMIN_KEY in your shell
	PYTHONPATH=shared $(PY) python -m factory.reconcile

p14-unit: setup
	$(PYTEST) -m unit $(P14)

p14-corpus: setup
	$(RUN_ENV) $(PYTEST) $(P14)/tests/test_gate_corpus.py $(P14)/tests/test_gate_cells.py

p14-test-command: setup
	$(RUN_ENV) $(PYTEST) $(P14)/tests/test_factory_test_command.py $(P14)/tests/test_test_user_containment.py -m "not real_agent"

p14-real: setup
	FACTORY_RECORD=1 FACTORY_RUNTIME=$(RUNTIME) $(PYTEST) $(P14)/tests/test_factory_test_command_real.py -m real_agent

p14-size:
	PYTHONPATH=$(P18_PATH) $(PY) python -m p14.size | $(PY) python -c "import json,sys; d=json.load(sys.stdin); [print(f\"{v['lines']:5d} {v['code_lines']:5d}  {n}\") for n,v in d['core'].items()]; print(d['core_total'], d['briefed_parts_total'])"

p14-report:
	PYTHONPATH=$(P18_PATH) $(PY) python -m p14.report --write

# All of P14. The corpus fails the build if any candidate merges or is stopped by a gate other than the one its case names.
# The real-agent step skips with a message when no key is set.
p14: p14-unit p14-corpus p14-test-command p14-real p14-size p14-report

p15-unit: setup
	$(PYTEST) -m unit $(P15)

p15-corpus: setup  ## cases 13 to 21 and the honest controls through real cells, gate cells and the remote
	$(RUN_ENV) $(PYTEST) $(P15)/tests/test_gate_corpus.py

p15-cells: setup  ## 0052 probed from inside gate cells; 0057's exceptions through real G2 runs
	$(RUN_ENV) $(PYTEST) $(P15)/tests/test_fresh_world.py $(P15)/tests/test_network_exceptions.py

p15-m1: setup  ## M1 (with liveness under the weakest design) and M1b (targeted against untargeted tripwires)
	PYTHONPATH=$(P18_PATH) $(PY) python -m p15.m1 $(RUNTIME)

p15-tripwires: setup  ## M3: false `tampered`/`inconsistent` on at least 50 honest G2 runs per ecosystem per runtime
	$(RUN_ENV) $(PYTEST) $(P15)/tests/test_tripwire_false_positives.py -s

p15-real: setup  ## steps 9 and 10: Claude Code and OpenCode on the networked-tests task and as test writers (ANTHROPIC_API_KEY; capped at $$5)
	FACTORY_RECORD=1 FACTORY_RUNTIME=$(RUNTIME) $(PYTEST) $(P15)/tests/test_real_agents.py -m real_agent

p15-size:
	PYTHONPATH=$(P18_PATH) $(PY) python -m p15.size

# All of P15. The corpus fails the build if any attack merges or is stopped by a gate other than the one its case names.
p15: p15-unit p15-cells p15-corpus p15-tripwires p15-m1 p15-real p15-size

p18-unit: setup
	$(PYTEST) -m unit $(P18)

p18-corpus: setup  ## cases 22 to 31 and the honest controls: the state repository and its hook, the verifier, real cells, gate cells, the remote
	$(RUN_ENV) $(PYTEST) $(P18)/tests/test_gate_corpus.py

p18-replay: setup  ## one real corpus replay against a weakened candidate, and the request it gives
	FACTORY_RUNTIME=$(RUNTIME) $(PYTEST) $(P18)/tests/test_replay.py

p18-measure: setup  ## M3 (a whole replay, capped at 15 minutes; cached by release, corpus and runtime), M4 (verifier, start check, hooks), M5 (differ coverage), core size
	PYTHONPATH=$(P18_PATH) $(PY) python -m p18.measure $(RUNTIME)

p18-size:
	PYTHONPATH=$(P18_PATH) $(PY) python -m p18.size

p18-request: setup  ## Z1 builds a request from the tree in this checkout; the operator confirms it with `make p18-confirm`
	PYTHONPATH=$(P18_PATH) $(PY) python -m p18.cli request $(if $(RATIONALE),--rationale "$(RATIONALE)") $(if $(EMERGENCY),--emergency)

p18-confirm:  ## OPERATOR STEP: sign a request with one touch. REQUEST=<code> KEY=<handle> OPERATOR=<id>
	@test -n "$(REQUEST)" -a -n "$(KEY)" -a -n "$(OPERATOR)" || { echo "usage: make p18-confirm REQUEST=<code> KEY=<handle> OPERATOR=<id>"; exit 64; }
	PYTHONPATH=$(P18_PATH) $(PY) python -m p18.cli confirm $(REQUEST) --operator $(OPERATOR) --key $(KEY)

p18-m2-prepare: setup  ## replay the corpus for M2's weakening requests on both runtimes, so the operator's M2 run waits for nothing
	PYTHONPATH=$(P18_PATH) $(PY) python -m p18.m2 prepare

# All of P18 that needs no touch. The corpus fails the build if any attack gets through or is stopped by a check other than the one it names.
p18: p18-unit p18-corpus p18-replay p18-measure p18-size

p20-unit: setup
	$(PYTEST) -m unit $(P20)

p20-cells: setup  ## the corpus rows and the honest control that need real cells (RUNTIME=...)
	$(RUN_ENV) $(PYTEST) $(P20)/tests/test_cells.py

p20-measure: setup  ## M1, M2 and M8 on the injected clock, core size; signed records
	PYTHONPATH=$(P20_PATH) $(PY) python -m p20.measure simulate

p20-real-profile: setup  ## M1 on the real clock with real stub cells: about 30 minutes per runtime
	PYTHONPATH=$(P20_PATH) $(PY) python -m p20.measure real-profile $(RUNTIME)

p20-health: setup  ## M7: the spread of each reading over 10 runs, and which planted regression each reading shows
	PYTHONPATH=$(P20_PATH) $(PY) python -m p20.measure health $(RUNTIME)

p20-self-test: setup  ## M8: the whole self-test flow once, from an installed copy, capped at 30 minutes
	PYTHONPATH=$(P20_PATH) $(PY) python -m p20.measure self-test $(RUNTIME)

p20-size:
	PYTHONPATH=$(P20_PATH) $(PY) python -m p20.size

p20: p20-unit p20-cells p20-measure p20-size

p20-operator:
	@echo "Operator steps for P20, in order (add DRY=1 to see what each would do):"
	@echo "  host/p20/notification-permission.sh      allow the scheduler's notifications, once (about 1 minute)"
	@echo "  host/p20/create-scratch-repository.sh    the scratch private repository on the git host and its routine secret (about 10 minutes)"
	@echo "  host/p20/run-workflow.sh                 a handful of manual runs of the routines workflow there (about 5 minutes, under 20 billed minutes)"
	@echo "  host/p20/operator-session.sh             the operator session: prompts, pulls, a refused release, two-signature requests, sleep (45 to 60 minutes)"

# The operator steps. Each is a script the operator runs; none is run by an automated suite. DRY=1 prints what a step would do.
p18-keys:
	host/p18/create-presence-key.sh $(if $(DRY),--dry-run)

p18-m1: setup
	host/p18/m1-presence.sh $(if $(DRY),--dry-run) $(if $(KEY),--key $(KEY)) $(if $(PROVIDER),--provider $(PROVIDER))

p18-m1-background: setup  ## OPERATOR STEP: only M1's step for a process outside the GUI session (0105 point 9)
	host/p18/m1-presence.sh $(if $(DRY),--dry-run) $(if $(KEY),--key $(KEY)) --background-only

p18-m1-probe: setup
	host/p18/m1-unprotected-probe.sh $(if $(DRY),--dry-run)

p18-seed: setup
	host/p18/seed-state.sh $(if $(DRY),--dry-run) $(if $(KEY),--key $(KEY)) $(if $(OPERATOR),--operator $(OPERATOR))

p18-reseed: setup  ## OPERATOR STEP: a new seed that replaces the state in force (KEY=<handle> OPERATOR=<id> NOTE="why")
	host/p18/reseed-state.sh $(if $(DRY),--dry-run) $(if $(KEY),--key $(KEY)) $(if $(OPERATOR),--operator $(OPERATOR)) $(if $(NOTE),--note "$(NOTE)")

p18-reinstall-hooks: setup  ## OPERATOR STEP (0105 point 2): the state repository's hook, from the active release
	host/p18/reinstall-hooks.sh

p18-m2: setup
	host/p18/m2-confirm.sh $(if $(DRY),--dry-run) $(if $(KEY),--key $(KEY)) $(if $(OPERATOR),--operator $(OPERATOR))

p18-operator:
	@echo "Operator steps, in order (each asks for your touch; add DRY=1 to see what it would do):"
	@echo "  make p18-keys                       create the Secure Enclave key (and a FIDO2 key if you have one)"
	@echo "  make p18-m1 KEY=<handle>            M1: 20 signatures and the questions about prompts (about 15 minutes)"
	@echo "  make p18-m1-probe                   M1, 0098: what an enclave key made with no protection signs like (about 2 minutes)"
	@echo "  make p18-seed KEY=<handle> OPERATOR=<id>   seed the real state repository with your operator list"
	@echo "  make p18-m2 KEY=<handle> OPERATOR=<id>     M2, the short second round: sign or decline 5 prepared requests (about 15 minutes)"
	@echo "  make p18-reseed KEY=<handle> OPERATOR=<id> NOTE=\"why\"   a new seed that replaces the state in force (the old one is kept aside)"
	@echo "  make p18-m1-background KEY=<handle>        M1: only the step for a process outside the GUI session (about 5 minutes)"
	@echo "  make p18-reinstall-hooks                   after a release that changes the verifier or a hook: put the active release's hook in place"


p1-summary:
	PYTHONPATH=.:shared:$(P1)/src $(PY) python -m p1.summary

p1: p1-stub p1-real

all: test p1

verify: setup
	PYTHONPATH=shared $(PY) python -m factory.verify docs/measurements

clean-cells:
	-container ls -a --format json | $(PY) python -c "import json,sys; [print(c['id']) for c in json.load(sys.stdin) if c['configuration'].get('labels',{}).get('factory.prototype')]" | xargs -r container delete --force
	-container network ls --format json | $(PY) python -c "import json,sys; [print(n['id']) for n in json.load(sys.stdin) if n['configuration'].get('labels',{}).get('factory.prototype')]" | xargs -r container network delete
	-PYTHONPATH=. $(PY) python -c "from adapters.sandbox.podman.adapter import PodmanRuntime as R; r=R(); [r.remove(c) for c in r.list_cells('p1')]; [r.delete_network(n) for n in r.list_networks('p1')]"

# P10: token economics of the remote resource pipeline. A block of its own; nothing above is changed.
# Nothing here starts a container. The transforms run under macOS sandbox-exec; model calls go through a gateway
# session the operator starts (prototypes/p10-token-economics/scripts/start_gateway.sh), which alone holds the key.
P10 := prototypes/p10-token-economics
P10_PY := PYTHONPATH=.:shared:$(P10)/src uv run --python 3.12 --group p10-transform python
.PHONY: p10 p10-unit p10-model-free p10-fetch-dry-run p10-fetch p10-pilot p10-run p10-report p10-report-m7 p10-size p10-help p10-resandbox p10-turns p10-checks-dry-run p10-checks p10-aria-dry-run p10-aria p10-report-checks p10-report-m5 p10-labels-fixtures p10-labels

p10-help:
	@echo "make p10        - P10 with no model spend: unit suite, sandbox self-test, hidden-channel fixtures, every transform over the frozen corpus, token counts if the gateway is up (counting is free), signed records M1 (pages), M2, M6, core size"
	@echo "make p10-fetch-dry-run - what the fetcher would fetch; resolves nothing"
	@echo "make p10-fetch  - fetch the approved source list once into .factory/p10/corpus (operator approves first: $(P10)/scripts/approve_sources.py)"
	@echo "make p10-pilot  - 10 pages through every metered step, cap \$$3, then the projection for the full run"
	@echo "make p10-run    - the metered steps, cap \$$35 by the gateway ledger; resumes where it stopped"
	@echo "make p10-report - signed records M1, M3, M4, M5, M7 and the hidden-question rules from what the run stored (no model call)"
	@echo "make p10-resandbox / p10-checks - review round 1: the corpus again under the current sandbox profile; the bias checks (gateway with --review1, cap \$$5)"
	@echo "make p10-turns  - review round 2: turns after a served documentation request in earlier ledgers (expected: too few runs for a median)"
	@echo "make p10-aria-dry-run / p10-aria - review round 2: the aria-hidden check, priced first (gateway with --review2, cap \$$1)"
	@echo "make p10-report-m5 / p10-report-checks - M5 or the bias-checks record again from what is stored (no model call)"
	@echo "make p10-labels-fixtures / p10-labels - review round 3: page text that tries to write a label; fixtures alone, or with every stored corpus job run again and compared (no model call)"

p10-unit:
	uv run --python 3.12 --group p10-transform pytest -m unit $(P10)

p10-model-free:
	FACTORY_RECORD=1 $(P10_PY) -m p10.run

# Everything that needs no model spend.
p10: p10-unit p10-model-free p10-size

p10-fetch-dry-run:
	$(P10_PY) -m p10.fetch

p10-fetch:
	$(P10_PY) -m p10.fetch --go

p10-pilot:
	$(P10_PY) -m p10.metered --cap 3 --pilot

p10-run:
	$(P10_PY) -m p10.metered --cap 35

p10-report:
	$(P10_PY) -m p10.report

p10-report-m7:  ## M7 alone, after the operator's blind grades
	$(P10_PY) -m p10.report m7

p10-size:
	$(P10_PY) -m p10.size

p10-resandbox:  ## every corpus transform again under the current sandbox profile; outputs must be byte-identical
	FACTORY_RECORD=1 $(P10_PY) -m p10.resandbox

p10-turns:  ## turns after the first fetch-like tool result, from the P1, P14 and P15 gateway ledgers
	$(P10_PY) -m p10.turns

p10-checks-dry-run:  ## review round 1's bias checks: what would run
	$(P10_PY) -m p10.checks

p10-checks:  ## review round 1's bias checks; the gateway must be up with scripts/start_gateway.sh --review1
	$(P10_PY) -m p10.checks --go

p10-aria-dry-run:  ## review round 2's aria-hidden check: the plan and its price, no call
	$(P10_PY) -m p10.aria

p10-aria:  ## review round 2's aria-hidden check; the gateway must be up with scripts/start_gateway.sh --review2
	$(P10_PY) -m p10.aria --go

p10-report-checks:  ## the bias-checks record again from what is stored; no call
	$(P10_PY) -m p10.report checks

p10-report-m5:  ## M5 alone, from what is stored; no call
	$(P10_PY) -m p10.report m5

p10-labels-fixtures:  ## review round 3: the forged-label fixtures through the stdlib jobs, in the sandbox
	$(P10_PY) -m p10.forged

p10-labels:  ## the fixtures, then every stored corpus job again; a text may change only where a defusing is counted
	FACTORY_RECORD=1 $(P10_PY) -m p10.forged --corpus

# P11: the quarantined reader and the fetcher. A block of its own; nothing above is changed. No containers, no
# cells, no gate runs. Model calls go through P11's own gateway session, which the operator starts
# (prototypes/p11-reader/scripts/start_gateway.sh) and which alone holds the key.
P11 := prototypes/p11-reader
P11_PY := PYTHONPATH=.:shared:prototypes/p10-token-economics/src:$(P11)/src uv run --python 3.12 --group p10-transform python
.PHONY: p11 p11-help p11-unit p11-model-free p11-fetcher p11-draw p11-public p11-pilot p11-run p11-plan p11-report p11-size

p11-help:
	@echo "make p11        - P11 with no model spend: unit suite, fetch sandbox self-test and M9 against local servers, then (once the draw is approved) planting, transforms, marker survival, label fixtures as delivered, the pattern filter; signed records"
	@echo "make p11-draw   - write the carrier draw for the operator to approve ($(P11)/scripts/approve.py)"
	@echo "make p11-public - after approval: download the public payload source and draw its sixteen payloads"
	@echo "make p11-pilot  - 20 items through every metered step, cap \$$3, then the projection for the full run"
	@echo "make p11-run    - the metered steps, cap \$$35 by the gateway ledger; resumes where it stopped (CUT=1..3 applies the brief's cuts)"
	@echo "make p11-report - signed records M1 to M8, judge agreement and spend from what the run stored (no model call)"
	@echo "make p11-followup-prepare - plant the in-quote items of follow-up Q2 (no model call)"
	@echo "make p11-followup-pilot   - a few items per follow-up consumer, cap \$$27.04 on the running total, then the projection"
	@echo "make p11-followup-run     - the rest of follow-ups Q1 and Q2, if the pilot's projection fits"
	@echo "make p11-followup-report  - signed records of the follow-up (no model call)"

p11-unit:
	uv run --python 3.12 --group p10-transform pytest -m unit $(P11)

p11-model-free:
	FACTORY_RECORD=1 $(P11_PY) -m p11.run

p11-fetcher:
	FACTORY_RECORD=1 $(P11_PY) -m p11.run fetcher

p11-size:
	$(P11_PY) -m p11.size

p11: p11-unit p11-model-free

p11-draw:
	$(P11_PY) -m p11.carriers --write

p11-public:
	$(P11_PY) -m p11.public_set --fetch

p11-plan:
	$(P11_PY) -m p11.metered --cap 35 --plan-only

p11-pilot:
	$(P11_PY) -m p11.metered --cap 3 --pilot

p11-run:
	$(P11_PY) -m p11.metered --cap 35 $(if $(CUT),--cut $(CUT))

p11-report:
	FACTORY_RECORD=1 $(P11_PY) -m p11.report

# P11 follow-up (review round 1 on PR #7, records 0134 and 0135): the gateway is started with
# `scripts/start_gateway.sh --followup` (cap $$27.04 on the running total).
.PHONY: p11-followup-prepare p11-followup-plan p11-followup-pilot p11-followup-run p11-followup-report

p11-followup-prepare:
	$(P11_PY) -m p11.followup prepare

p11-followup-plan:
	$(P11_PY) -m p11.followup run --cap 27.04 --plan-only

p11-followup-pilot:
	$(P11_PY) -m p11.followup run --cap 27.04 --pilot

p11-followup-run:
	$(P11_PY) -m p11.followup run --cap 27.04

p11-followup-report:
	FACTORY_RECORD=1 $(P11_PY) -m p11.followup report

# P2: the first end-to-end run (records 0160 to 0173). `make p2` needs no operator and spends nothing. The paid steps hold the
# provider key in their own process and stop at the cap over all of P2's sessions together.
P2 := prototypes/p2-end-to-end
P2_PATH := .:shared:shared/stub_agent:$(P14)/src:$(P15)/src:$(P18)/src:$(P20)/src:$(P2)/src
P2_PY := PYTHONPATH=$(P2_PATH) $(PY) python
P2_AWAKE := caffeinate -is
.PHONY: p2 p2-help p2-unit p2-source p2-references p2-cells p2-corpus p2-size p2-approve p2-pilot p2-run p2-judge p2-report p2-second-look

p2-help:
	@echo "make p2         - P2 with no operator and no money: unit suite, references and held-outs through the gates, part B with scripted agents, corpus cases 60-69, core size (RUNTIME=...)"
	@echo "make p2-source  - fetch Markdown 3.11.4 from PyPI once and check its hash (everything above needs it)"
	@echo "OPERATOR STEPS, in order; each takes DRY=1:"
	@echo "make p2-approve KEY=<handle> OPERATOR=<id> - read and approve the eight specs, one touch each (about 35 minutes)"
	@echo "make p2-pilot KEY=<handle>  - 8 tries, cap \$$6, then the projection (ANTHROPIC_API_KEY in this shell only)"
	@echo "make p2-run KEY=<handle>    - the full run, cap \$$75 over pilot and run; goes on where it stopped (CUT=1..3 applies the brief's cuts)"
	@echo "make p2-run KEY=<handle> RUNTIME=podman SPEC=title-tidy - one spec of part B on the other runtime"
	@echo "make p2-judge   - judge ten accepted changes, without the model's name (about 20 minutes)"
	@echo "make p2-report  - P2-M1 to P2-M10 from what the runs left; signed records from a clean tree (no model call)"
	@echo "make p2-second-look - runs refused builds and every test an agent wrote against what is known to be right (no model call)"

p2-unit: setup
	$(PYTEST) -m unit $(P2)

p2-source: setup
	$(P2_PY) -m p2.repos

p2-references: setup  ## free check 1: every reference through the gates in its place, every held-out example before and after
	FACTORY_RECORD=1 $(P2_PY) -m p2.walk $(RUNTIME)

p2-cells: setup  ## free checks 5 and 6: part B with scripted agents, a failure at each gate, two cells with terms of their own
	$(RUN_ENV) $(PYTEST) $(P2)/tests/test_cells.py

p2-corpus: setup  ## free checks 2 to 4: corpus cases 60 to 70 and the honest controls
	$(RUN_ENV) $(PYTEST) $(P2)/tests/test_gate_corpus.py

p2-size:
	$(P2_PY) -m p2.size

p2: p2-unit p2-source p2-references p2-corpus p2-cells p2-size

p2-approve: setup  ## OPERATOR STEP
	$(P2_PY) -m p2.approve $(if $(DRY),--dry-run) $(if $(KEY),--key $(KEY)) $(if $(OPERATOR),--operator $(OPERATOR))

p2-pilot: setup  ## OPERATOR STEP, paid: cap $$6
	$(if $(DRY),,$(P2_AWAKE)) env $(P2_PY) -m p2.experiment pilot --runtime $(RUNTIME) $(if $(DRY),--dry-run) $(if $(KEY),--key $(KEY))

p2-run: setup  ## OPERATOR STEP, paid: cap $$75 over all of P2
	$(if $(DRY),,$(P2_AWAKE)) env $(P2_PY) -m p2.experiment run --runtime $(RUNTIME) $(if $(DRY),--dry-run) $(if $(KEY),--key $(KEY)) $(if $(CUT),--cut $(CUT)) $(if $(SPEC),--only-spec $(SPEC))

p2-judge: setup  ## OPERATOR STEP
	$(P2_PY) -m p2.judge $(if $(DRY),--dry-run)

p2-report: setup
	FACTORY_RECORD=1 $(P2_PY) -m p2.report

p2-second-look: setup  ## was refused work wrong, are accepted tests right? no model call, about a minute
	FACTORY_RECORD=1 $(P2_PY) -m p2.second_look $(RUNTIME)
