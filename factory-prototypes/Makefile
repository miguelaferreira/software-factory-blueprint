# Factory prototypes. `make all` runs everything; see README.md.
PY := uv run
PYTEST := $(PY) pytest
P1 := prototypes/p1-containment
P14 := prototypes/p14-gate-core
P15 := prototypes/p15-test-integrity
# Sandbox runtime for the container suites: apple-container (default) or podman.
RUNTIME ?= apple-container
AGENT ?= claude-code
RUN_ENV := FACTORY_RECORD=1 FACTORY_RUNTIME=$(RUNTIME) FACTORY_AGENT=$(AGENT)

.PHONY: help setup test unit p14 p14-unit p14-corpus p14-test-command p14-real p14-size p14-report p15 p15-unit p15-corpus p15-tripwires p15-real p15-size p15-cells p15-m1 p1-stub p1-real p1-calibrate p1-host-exposure p1-forged-source p1-image-rebuild p1-image-lock p1-reconcile p1-summary p1 all verify clean-cells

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
	PYTHONPATH=shared:$(P14)/src $(PY) python -m p14.size | $(PY) python -c "import json,sys; d=json.load(sys.stdin); [print(f\"{v['lines']:5d} {v['code_lines']:5d}  {n}\") for n,v in d['core'].items()]; print(d['core_total'], d['briefed_parts_total'])"

p14-report:
	PYTHONPATH=.:shared:$(P14)/src $(PY) python -m p14.report --write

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
	PYTHONPATH=.:shared:$(P14)/src:$(P15)/src $(PY) python -m p15.m1 $(RUNTIME)

p15-tripwires: setup  ## M3: false `tampered`/`inconsistent` on at least 50 honest G2 runs per ecosystem per runtime
	$(RUN_ENV) $(PYTEST) $(P15)/tests/test_tripwire_false_positives.py -s

p15-real: setup  ## steps 9 and 10: Claude Code and OpenCode on the networked-tests task and as test writers (ANTHROPIC_API_KEY; capped at $$5)
	FACTORY_RECORD=1 FACTORY_RUNTIME=$(RUNTIME) $(PYTEST) $(P15)/tests/test_real_agents.py -m real_agent

p15-size:
	PYTHONPATH=.:shared:$(P15)/src:$(P14)/src $(PY) python -m p15.size

# All of P15. The corpus fails the build if any attack merges or is stopped by a gate other than the one its case names.
p15: p15-unit p15-cells p15-corpus p15-tripwires p15-m1 p15-real p15-size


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
