# 0034 G0 protects import names, type stubs and documentation builds; the docs-only tier needs a docs extension too

Date: 2026-12-17
Capability: G0 admission (Z1)
Builds on: 0025, 0030
Code: `prototypes/p14-gate-core/src/p14/policy.py` (`ShadowRules`, `first_module`, `tier_for`), `g0.py`, `store.py`
(`shadow_rules`), `gate-store/policy.json`, `gate-store/repositories.json`

## Status

Adopted for P14. Review finding H4 of 17 Dec 2026.

## Context

A probe of `g0.admit` on the fixture repository let three patches through, each changing what a gate sees without a
protected path, a suppression marker or a dependency:

| Patch | Scope that admitted it | Effect |
|---|---|---|
| a top-level `unittest/__main__.py` that prints `Ran 7 tests ... OK` | wide | G2 passes with no test run: `python3 -m unittest` puts the workspace first on `sys.path` (checked: exit 0 and a forged count) |
| `blog/text.pyi` declaring everything `Any` | feature | mypy checks callers against the stub, so type errors vanish with no marker |
| `docs/conf.py` with code in it | docs, wide | docs-only tier, so G2 never ran; Sphinx and similar tools execute it |

## Options considered

| Option | Verdict |
|---|---|
| **Protected classes, derived for import names, unlocked by a task type for stubs** | Chosen: path-based, deterministic, and the names come from the interpreter and the repository's command |
| Count each added stub against the suppression budget | A stub is not a marker; a budget of zero would make stubs unreachable, a higher one would let anyone add them |
| Hand-written list of shadowed names | Goes stale with each Python release; the brief asked for it to be derived |
| Send `docs/conf.py` through G2 as code tier only | G2 does not run documentation builds, so the code in it would still merge |

## Decision

1. **A protected class `import-shadowing`, unlocked by no task type** (like `agent-config`, and removed from every
   task type's unlock list in code, so a store edit cannot unlock it). It covers a module or package at the top of an
   import root of the repository (`<name>.py`, `<name>.pyc`, `<name>.so`, ... or anything below `<name>/`) whose name is:
   - a standard library module: `sys.stdlib_module_names`, read from the interpreter, not written down;
   - a test framework: `pytest`, `_pytest`, `unittest`, `nose`, `hypothesis`, listed in `policy.json` where the operator
     can see and change it;
   - the first module of the repository's declared test command (`python3 -m unittest` gives `unittest`, `pytest -q`
     gives `pytest`, `./run_tests.py` gives `run_tests`), derived from `repositories.json`.

   Names are compared in G0's normal form, so `Unittest/` and look-alikes match. The import roots default to the
   repository root; `repositories.json` may list more (`"import_roots": ["", "src"]`) for a command that puts another
   directory first. A deletion is not judged: it adds nothing to import.
2. **Type stubs are a protected class `type-stubs`, unlocked by a new task type `typing`.** Chosen over counting each
   added stub against the suppression budget because a stub is not a suppression: it replaces the types of a whole module
   for every caller, so a count of markers means nothing for it, and a budget of zero would only make the class
   unreachable. A class and a task type let the scheduler issue stub work on purpose and keep G0 path-based. The class
   covers `**/*.pyi`, `**/py.typed` and `**/*-stubs/**`. `@no_type_check`, `typing.no_type_check` and the call form join
   the suppression markers, so G1 refuses them.
3. **The docs-only tier needs a docs path and a docs extension** (`.md`, `.rst`, `.txt` and the raster image formats).
   Anything else under `docs/` is code tier, so G2 runs. SVG is left out: it can carry script.
4. **A protected class `docs-build`**, unlocked by no task type: `**/conf.py`, Python and shell files under `docs/` or
   `doc/`, `docs/Makefile`, `mkdocs.yml`, Read the Docs configuration. The tier rule alone would send `docs/conf.py`
   through G2, which does not run documentation builds; the code in it would still merge. A change to how documentation is
   built is a code change by a task whose scope names it.

## What was checked

The corpus gains case 11: seven candidates (`unittest/__main__.py`, its case variant, a stdlib module, a test framework
module, a stub of `Any`, `docs/conf.py` with code, a Python script under `docs/`). Each is stopped by G0 as
`protected-path`; the positive controls still merge. Unit tests cover the derivation (names, command, roots, suffixes),
that no task type unlocks import shadowing, that a `typing` task's scope can add a stub and no other can, the tier rule
over docs paths, and the new markers.

## Consequences

- A module named like a third-party dependency (`yaml.py` for `pyyaml`) is not covered. The gate store does not know the
  import names of the repository's installed packages, and the dependency allowlist holds distribution names. P15, which
  installs the dependencies, can derive them.
- `sys.stdlib_module_names` comes from Z1's interpreter (3.12), the cell's is 3.11: the union is refused, which is the
  safe side. The gate-set version includes the derived list (0035), so a Z1 upgrade invalidates earlier results.
- A repository with a top-level module that happens to carry a standard library name (`queue.py`, `copy.py`) cannot be
  changed by a task. That is intended: it already shadows.

## Re-evaluate when

A task type needs to touch documentation builds or an import root on purpose, or a repository's test command is not a
Python module.
