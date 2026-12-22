# P12: The package path

Throwaway prototype. It replaces the pipeline design's guesses about packages with measurements: how much friction a
cooldown, a script policy and name checks cause, and whether they stop a package that a page told an agent to use.
Decision records 0137 to 0146.

## Status

| Part | State |
|---|---|
| Bypass bench of package managers and one mirror product (M1) | Run once, results in record 0138; the signed record is not written yet |
| Mirror, admission rules, name lists, catalogue | Built; unit tests on synthetic packages |
| Build cells on the mirror only | Built; both runtimes tried by hand with synthetic packages, no signed record yet |
| G0 on the catalogue | Built; unit tests |
| Security fast path, typed request (F2), operator approval | Not built |
| Corpus cases, M2 to M10, agent runs | Not started |

## What is already different from the design

- Every session that builds an environment now needs a mirror (record 0144). A session gets one that knows the names in
  its own locks and fetches from the public registries. Without one a build fails with `no-route-to-a-mirror`.
- P15's README still says that build cells have open egress. That text stays until M10's probe has passed on both
  runtimes in a recorded run.

## Guesses tested

None measured yet. H1 to H12 are answered here when M1 to M10 are in.

## How to run

From `factory-prototypes/`:

```bash
uv run pytest -m unit prototypes/p12-package-path
```
