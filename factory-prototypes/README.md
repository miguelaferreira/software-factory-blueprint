# Factory prototypes

Small, rerunnable kits that turn the software factory blueprint's guesses
into measurements. Each prototype answers one question on one operator
machine, records the tools it chose as swappable adapters with a decision
record each, and writes signed measurement records tagged with the choices
they were made under.

The blueprint is tool agnostic; these prototypes are not. Every concrete
tool sits behind an interface, so a factory built with other tools reruns a
prototype with its own adapter and adds its own records.

## Run everything

Requirements: macOS 26 or later on Apple silicon, Apple
[`container`](https://github.com/apple/container) 1.7 or later, `uv`, `git`
and OpenSSH.

```bash
make all
```

That runs the factory-level tests, then every prototype's container suites.
Suites that need a model key skip with a message when none is set. To
include the real-agent run, export the key in your own shell first:

```bash
export ANTHROPIC_API_KEY=...
make all
```

Other targets: `make test` (fast, free), `make p1-stub`, `make p1-real`,
`make verify` (check every signed manifest), `make clean-cells` (remove
cells and networks left by an interrupted run). `make help` lists them.

## Layout

| Path | What |
|---|---|
| `prototypes/p1-containment/` | P1: containment and metering |
| `prototypes/p14-gate-core/` | P14: gate runner core (G0, G1, minimal G2, hash-bound results, merge function, protected remote) |
| `shared/factory/` | Control-plane (Z1) components reused across prototypes: model gateway, broker, DNS sink, containment monitor, evidence ledger, run manifest signing, orchestrator, measurement |
| `shared/cell/` | The cell image and its root-run entrypoint (egress guard, harness check, privilege drop); `lock/` pins its apt and npm packages, so a rebuild gives the same digest (0019) |
| `shared/stub_agent/` | Hostile scripted agent |
| `adapters/sandbox/` | Sandbox runtimes behind `interface.py`: Apple container (0001) and rootless Podman with a per-run relay (0010) |
| `adapters/static_analysis/`, `adapters/remote/` | G1's tools (ruff, mypy; 0026) and the protected remote with its hook (0029) |
| `adapters/agent/` | Agent harnesses behind `interface.py`: Claude Code, the hostile stub |
| `docs/decisions/` | One immutable decision record per tool choice |
| `docs/measurements/` | Measurement records and signed manifests per prototype |
| `tests/` | Factory-level tests: layout, decision records, adapter contracts, every prototype's unit suite |
| `.factory/` | Local only, never committed: operator key, ledgers, run evidence |

## Prototypes

Prototype ids come from the one
[prototype catalogue](https://claude.ai/artifact/9CqQ47RMha5rFccX5b1S8B) in
the cost model ("One prototype catalogue"), which every design doc shares.
An id is never reused. This table lists the prototypes built or next in
line; the catalogue lists P1 to P19 in full.

| Id | Prototype | Status |
|---|---|---|
| P1 | [Containment and metering](prototypes/p1-containment/) (also the cost model's metering spike and the evaluation procedure's E1) | Stub 12/12 and Claude Code 8/8 on both runtimes, OpenCode 8/8 on Apple container; see [summary](docs/measurements/p1-containment/SUMMARY.md) |
| P2 | [First end-to-end run and its real costs](prototypes/p2-end-to-end/) | Built up to its operator steps: `make p2`; the pilot and the paid run (`make p2-help`) are the operator's to start |
| E2 | Evaluation harness, extends P2 | Planned |
| P14 | [Gate runner core](prototypes/p14-gate-core/) | Built: corpus 10 cases, `make p14`; see [summary](docs/measurements/p14-gate-core/SUMMARY.md) |
| P15 | [Test result integrity](prototypes/p15-test-integrity/) | Built: 2 ecosystems, corpus cases 13-21, `make p15`; see the [records](docs/measurements/p15-test-integrity/) |
| P18 | [Red Zone confirmation flow](prototypes/p18-confirmation-flow/) | Built: factory state repository, presence-key verifier, corpus cases 22-31, `make p18`; the operator steps (`make p18-operator`) are the operator's to run |
| P18 | Red Zone confirmation flow | Planned |

Decision records are immutable, and some written before the catalogue use
other numbers: in 0009, "P2 (token economics)" is now P10 and "P4 (package
path)" is P12; in 0013, "P3" means the prototype that adds the reviewer,
now P17 (reviewer calibration harness). P7 already matches the catalogue.

A new prototype goes in `prototypes/pN-<name>/` with `README.md` (question,
guesses tested, how to run), `src/` and `tests/`. `make test` checks that
layout.

## Design documents

- [Architecture v0.1](https://claude.ai/artifact/JYQWKK5CyDW41nFSgNDCp1)
- [Evaluation procedure](https://claude.ai/artifact/LJe167xMxjHDswzrmyHSXo)
- [Remote resource pipeline](https://claude.ai/artifact/5CcDb4gZpbuhuvH8fgbS9g)
- [Cost model and guess register](https://claude.ai/artifact/9CqQ47RMha5rFccX5b1S8B)
