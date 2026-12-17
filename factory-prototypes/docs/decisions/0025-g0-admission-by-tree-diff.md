# 0025 G0 admission is decided on the trees a patch produces, with git as the tool

Date: 2026-12-16
Capability: gate runner, G0 admission (Z1)
Code: `prototypes/p14-gate-core/src/p14/g0.py`, `gitutil.py`, `policy.py`

## Status

Adopted for P14.

## Context

A patch names paths in many ways: renames and copies, a symlink added or retargeted, a path that differs only in case on
a case-insensitive file system, `..` and absolute paths, mode changes, binary deltas, submodules, and files git itself
acts on (`.gitattributes` filters and `export-ignore`, `.gitmodules`, hook directories). A rule that reads the patch's
headers has to agree with git on every one of them, and any disagreement is a way in.

## Options considered

| Option | Agrees with what is applied? | Notes |
|---|---|---|
| Parse the unified diff headers and judge the paths they name | Only as far as the parser matches git | One parser to maintain and to get wrong: quoting, `rename from`, `copy to`, `Subproject commit` |
| Apply the patch to a working tree and look at the files | Yes | `git apply` into a directory: a symlink in the patch or the base could carry a write outside it; the host's file system folds case |
| **Apply to an index in a scratch object store and compare trees** | By construction | `git apply --cached` writes no file. The result is read from `git diff-tree --no-renames`: what differs is the delete and the add that a rename is, a copy is an add, and a symlink or submodule is a mode |
| A diff library of our own | No | The same agreement problem, written by us |

## Decision

The third. G0 reads the base tree and the result tree and judges every entry that differs:

- the path (`policy.path_problem`): empty, absolute, `..` or `.` components, `.git` in any case, characters a file system
  ignores or aliases (trailing dot or space, zero-width, bidirectional controls, 8.3 names, colons, backslashes), and
  non-UTF-8 bytes;
- the mode: symlinks (added, retargeted or removed), submodules, any mode change, any new executable file;
- the content: binary data (also any patch with a `GIT binary patch` section, refused before it is applied, since a
  delta can expand without bound), a per-file size limit, and the dependency rules (`requirements*.txt`,
  `pyproject.toml`, `package.json` parsed; other manifests refused as unreadable; added names must be on the allowlist, plain
  names only; install-script keys refused);
- the scope manifest and the protected classes (tests, test setup, test-runner config, CI, gate config, lock files, git-acted
  files, and 0013's agent-config list) that the task type does not unlock. A scope never unlocks a protected class;
- size: files, changed lines (from `--numstat`), patch bytes;
- paths a case-insensitive file system would fold together, new in the result and not in the base.

Everything is compared in one normal form (NFKC, ignorable characters removed, case folded). The commit text has its own
checks: length, control and invisible characters, known secret formats, and a Shannon-entropy limit on long tokens.

git runs with no system or global configuration, no hooks, no external diff, no attributes file, and a scratch object
directory with the real repository as alternate, so nothing a patch writes lands in the gate runner's repository.

## Consequences

- G0 reports many findings at once (gate, code, location, message), so one rejection tells the worker everything.
- A rule that is too strict fails closed: legitimate executable scripts, symlinks and binary assets are refused until policy
  has a task type for them.
- `git apply` is the parser. A bug in it is a bug in G0, so the gate set records git's version in its conditions.
- Lint and type configuration files (`ruff.toml`, `mypy.ini`) are deliberately not protected classes: G1 never reads them,
  and a task whose scope reaches them is how the corpus shows that (case 3).

## Re-evaluate when

A second ecosystem needs other manifests (P15); binary assets or executables become legitimate; git changes how `apply
--cached` treats a path.
