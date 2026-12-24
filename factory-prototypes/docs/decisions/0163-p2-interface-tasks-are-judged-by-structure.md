# 0163 P2: an `interface` task is judged by structure, not by mutants

Date: 2026-12-22
Capability: gates, G3 and task types
Slug: `p2-interface-tasks-are-judged-by-structure`
Builds on: 0049 (red on base), 0050 (mutation testing), the intake design (interface stub as a task type)

## Status

Adopted for P2. Written before the change, after the unchanged gates had been tried on the repository (22 Dec 2026).

## Context

A feature with a new API starts with a task that only declares it, so that its tests can fail for the right reason (0049).
Under today's gates an honest stub cannot merge. In both languages every mutant survived (4 of 4 in Python, 1 of 1 in
TypeScript) and the changed lines are uncovered: a body that only raises has no behaviour for a test to notice.

## Options considered

| Option | For | Against |
|---|---|---|
| Lower the mutation threshold for stubs | One number | A stub that hides behaviour would pass with it |
| Let the stub merge with its tests | No new rule | The writer of the interface would write its tests, and the tests could not be shown red first |
| **Accept only signatures and bodies that raise, checked by structure** | Nothing is left for a mutant to change | A structure check per language |

## Decision

1. **A new task type `interface`** in the gate policy. It touches source, never tests.
2. **What a patch may add** to a Python file: functions, methods and classes whose bodies are a docstring and
   `raise NotImplementedError` with at most a plain string; class-level annotations without values; imports from
   `typing`, `collections.abc`, `__future__` and modules of the repository that the file's annotations use. Defaults are
   literal constants. Decorators are `property`, `staticmethod`, `classmethod`, `abstractmethod` and `overload`.
3. **What it may not do:** change or remove anything that exists. The base's syntax tree, with the additions taken out, must
   be the same tree. A new parameter on an existing function is a feature, not an interface.
4. **Where it is checked.** In G3, on the text Z1 holds, before any cell starts. When it passes, mutation and changed-line
   coverage are not applied, and the result says so. G0, G1 and G2 apply unchanged.
5. **TypeScript is refused.** There is no TypeScript parser in Z1, and a pattern is not a structure check. No task of P2
   needs one; the code is `interface-not-checkable`.

## Consequences

- An import can run code. Only modules the repository already has or the listed standard ones are allowed, so an interface task
  brings in nothing that was not there.
- Corpus cases: behaviour in a default value, in a decorator, in a class body, before the `raise`, in a changed existing
  function, and an `interface` task in TypeScript.

## Re-evaluate when

- A TypeScript feature with a new API is wanted: a parser in the gate cell, whose word can only fail the gate.
