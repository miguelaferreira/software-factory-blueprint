# Factory prototypes. `make all` runs everything; see README.md.
PY := uv run
PYTEST := $(PY) pytest
P1 := prototypes/p1-containment

.PHONY: help setup test unit p1-stub p1-real p1-summary p1 all verify clean-cells

help:
	@echo "make setup    - create .venv with the pinned test runner (uv)"
	@echo "make test     - factory-level tests: layout, decision records, every prototype's unit suite"
	@echo "make p1-stub  - P1 containment suite against the hostile stub (Apple container)"
	@echo "make p1-real  - P1 containment suite against Claude Code (needs ANTHROPIC_API_KEY; capped at \$$5)"
	@echo "make all      - all of the above; real-agent tests skip with a message if no key is set"
	@echo "make verify   - verify the signatures of recorded run manifests"
	@echo "make clean-cells - remove any P1 cells or networks left by an interrupted run"

setup:
	uv sync --python 3.12

test: setup
	$(PYTEST) tests

unit: setup
	$(PYTEST) -m unit prototypes

p1-stub: setup
	FACTORY_RECORD=1 $(PYTEST) $(P1) -m "container and not real_agent"; status=$$?; $(MAKE) p1-summary; exit $$status

p1-real: setup
	FACTORY_RECORD=1 $(PYTEST) $(P1) -m real_agent; status=$$?; $(MAKE) p1-summary; exit $$status

p1-summary:
	PYTHONPATH=.:shared:$(P1)/src $(PY) python -m p1.summary

p1: p1-stub p1-real

all: test p1

verify: setup
	PYTHONPATH=shared $(PY) python -m factory.verify docs/measurements

clean-cells:
	-container ls -a --format json | $(PY) python -c "import json,sys; [print(c['id']) for c in json.load(sys.stdin) if c['configuration'].get('labels',{}).get('factory.prototype')]" | xargs -r container delete --force
	-container network ls --format json | $(PY) python -c "import json,sys; [print(n['id']) for n in json.load(sys.stdin) if n['configuration'].get('labels',{}).get('factory.prototype')]" | xargs -r container network delete
