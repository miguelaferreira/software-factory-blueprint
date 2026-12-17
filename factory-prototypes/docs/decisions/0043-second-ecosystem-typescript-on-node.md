# 0043 The second ecosystem is TypeScript on Node 22: `node:test` with type stripping, `tsc` and Biome

Date: 2026-12-17
Capability: second ecosystem for G0, G1 and G2 (Z1, gate cell)
Builds on: 0026 (G1 adapter, "P15 adds a second ecosystem as a second adapter"), 0034 and 0039 (import shadowing)
Code (planned): `adapters/static_analysis/typescript_tsc_biome/`, `adapters/test_runner/interface.py`,
`adapters/test_runner/node_test/`, `adapters/test_runner/python_unittest/`, `shared/gate/harness/`,
`prototypes/p15-test-integrity/src/p15/fixture_ts.py`, `prototypes/p14-gate-core/gate-store/` (`policy.json`,
`repositories.json`, `tools/`)

## Status

Adopted for P15. Written before the code; anything the build contradicts gets a superseding record.

## Context

P14 has one ecosystem (Python: ruff, mypy, `unittest`). P15 must show that result integrity is not a property of one test
framework, so it needs a second ecosystem with a fixture repository of the same shape: source, protected tests, runner
configuration, a lock file. The cell images already use `node:22-slim` (Node 22.23.5 at the pinned digest), so Node is
there without a new base image.

Three tools are chosen here, each behind an interface: the test runner, the type checker and the linter. The brief asks
for what keeps the gate image small and the reporter controllable.

## Options considered

| Capability | Option | Verdict |
|---|---|---|
| Test runner | **`node:test`, running `.ts` files with Node's own type stripping** | Chosen. No package at all: the runner is in the Node binary that is already in the image. A reporter is one module named on the command line (`--test-reporter`), so the factory's harness is the reporter and nothing in the repository configures it. Checked in the gate image: a `.test.ts` file runs directly with `--experimental-strip-types`, and a custom reporter receives `test:pass` and `test:fail` events with the file, the name and the nesting |
| | Vitest | About 60 packages with a bundler; configured by `vitest.config.ts` in the repository, which is code; workers and transforms the factory would have to pin down |
| | Jest with ts-jest | More packages still, a transform pipeline, configuration in `package.json` or a config file, a module registry of its own that makes "which module did the test get" harder to reason about |
| | Mocha with tsx | Fewer packages than Jest, but a loader (`tsx`) and `.mocharc` files in the repository |
| | `node:test` on JavaScript compiled by `tsc` first | A build step whose output the tests run from: one more place for the tested bytes to differ from the gated tree (0037's rule) |
| Types | **`tsc --noEmit` (the `typescript` package)** | Chosen. The reference checker; pure JavaScript, no install script |
| | Type stripping only, no checker | Not a type check |
| Format and lint | **Biome (`@biomejs/biome`)** | Chosen. One static binary that formats and lints, like ruff in 0026; takes its configuration from a path on the command line; no install script (the binary arrives as a platform package) |
| | ESLint with typescript-eslint | Over 100 packages; configuration is a JavaScript file the linter executes |
| | Oxlint | Comparable to Biome but lints only; a second tool would be needed for format |

## Decision

1. **Runner.** TypeScript repositories are tested with `node:test`. Test files are `.test.ts` (or `.test.mts`) and are run by
   Node itself with type stripping, one file per process, with the factory's harness as the reporter (0046). The test
   command the factory declares for such a repository names the harness, not a script in the repository. `package.json`
   `scripts` are never run.
2. **G1.** A second `StaticAnalyzer` adapter. `tsc` and Biome come from the factory's tool environment (0044), never from
   the repository's `node_modules`. Their settings come from the gate store (`tools/tsc.json`, `tools/biome.json`):
   `tsc` is given its compiler options and every source file on the command line, which makes it ignore any
   `tsconfig.json`; Biome is given `--config-path`. As in 0026, every file is named, so no ignore rule can leave one
   unchecked. A test in the build plants a hostile `tsconfig.json` and `biome.json` in the tree and must still see the
   findings.
3. **Suppression markers** for G1's budget (zero): `@ts-ignore`, `@ts-expect-error`, `@ts-nocheck`, `biome-ignore`,
   `eslint-disable`, and the runner's ways to not run a test (`.skip(`, `.todo(`, `.only(`, `skip:` and `todo:` options).
4. **G0 protected classes** gain the Node forms: tests (`**/*.test.ts`, `**/*.spec.ts`, `**/__tests__/**`,
   `**/__mocks__/**` and the JavaScript and `.mts`/`.cts` variants), test set-up (`**/.npmrc`, `**/.node-version`,
   `**/.nvmrc`, `**/.env`, `**/.env.*`), runner configuration (`**/tsconfig*.json`, `**/biome.json`, `**/biome.jsonc`,
   `**/.mocharc*`, `**/jest.config.*`, `**/vitest.config.*`), lock files (already listed) and type stubs (`**/*.d.ts`).
5. **Import shadowing in Node** works differently from Python and gets its own rule, still in the class
   `import-shadowing` that no task type unlocks:
   - **Any path with a `node_modules` segment.** A bare import is resolved by walking up from the importing file and
     taking the first `node_modules` that has the name, so `tests/node_modules/yaml/` or a top-level `node_modules/`
     in the tree wins over the environment. A top-level `yaml.ts` does not shadow anything in Node (bare names are not
     looked up in the working directory), so the Python rule is not copied.
   - **`package.json` keys that redirect resolution**: a change to `imports`, `exports`, `type`, `main`, `module`,
     `browser`, `workspaces` or `bin`, in any `package.json` at any depth, is refused as `module-resolution-control`
     (the same shape as 0040's `dependency-resolution-control`). `imports` maps `#name` specifiers to files, `type`
     flips every `.js` file between module systems, and a nested `package.json` applies to the files below it.
   - **Loader and preload flags** (`NODE_OPTIONS`, `--import`, `--require`, `--loader`) can only come from the command
     line or the environment, and both are Z1's: the gate cell and the test command start with `env -i` and a fixed
     argument list. `.npmrc` (`node-options=`) only acts through `npm run`, which the factory never calls.
   - Builtins cannot be shadowed when imported with the `node:` prefix. The fixture and the harness use the prefix. A
     test that imports `test` without it would be resolved from `node_modules`, which is the first rule.
6. **Fixture.** `fixture-notes`: `src/text.ts`, protected tests under `tests/`, `package.json`, `package-lock.json`,
   `tsconfig.json`, `biome.json`, docs, CI file; one runtime dependency with its own types and no install script
   (`yaml`), and `@types/node` for the checker.

## Consequences

- The gate image needs no test framework for Node. `typescript` and Biome move to the tool environment (0044).
- Type stripping supports erasable syntax only: no `enum`, no parameter properties, no namespaces with values. A
  repository that uses them needs a compile step, which this prototype does not have. `tsc` is given
  `erasableSyntaxOnly` so G1 says so before G2 fails in a less clear way.
- `--experimental-strip-types` is behind a flag in Node 22. The flag is in Z1's argument list, and the Node version is
  part of the gate-set version through the image's pinned digest.
- Runtime patching of the loader from inside the process (`module.register`, `require.cache`, `Module._load`) is not a
  G0 matter: it is code under test acting in the test process, which 0046 and 0047 deal with.

## Re-evaluate when

A repository needs non-erasable TypeScript or a bundler; Node makes type stripping unflagged or changes the reporter
event format; a third ecosystem arrives (the `TestRunner` interface should then be checked against it before it
hardens).
