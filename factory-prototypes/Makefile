# Factory prototypes. `make all` runs everything; see README.md.
PY := uv run
PYTEST := $(PY) pytest
P1 := prototypes/p1-containment
# Sandbox runtime for the container suites: apple-container (default) or podman.
RUNTIME ?= apple-container
AGENT ?= claude-code
RUN_ENV := FACTORY_RECORD=1 FACTORY_RUNTIME=$(RUNTIME) FACTORY_AGENT=$(AGENT)

.PHONY: help setup test unit p1-stub p1-real p1-calibrate p1-host-exposure p1-forged-source p1-image-rebuild p1-image-lock p1-reconcile p1-summary p1 all verify clean-cells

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
