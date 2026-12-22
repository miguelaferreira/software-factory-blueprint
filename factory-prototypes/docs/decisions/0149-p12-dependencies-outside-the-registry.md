# 0149 P12: dependencies from outside the registry, and what a resolver on this machine may reach

Date: 2026-12-22
Capability: registry mirror, build cells, measurement (M4, M10)
Slug: `p12-dependencies-outside-the-registry`
Builds on: 0138, 0144, 0148
Code: `prototypes/p12-package-path/measure/{trees,m10}.py`

## Status

Adopted for P12.

## Context

A published package may name a dependency at a git host. M10's first npm project had two, below a development tool. Its
build through the mirror failed: the cell has no route to that host. The same package showed a mistake in M4. Its
resolutions run npm on the operator's machine, and npm had fetched those two dependencies from the git host by itself,
outside the three registry hosts the operator had approved. npm had also fetched archives with bundled dependencies from
the public registry directly, because the script had turned off npm's change of host.

## Options considered

| Question | Option | Verdict |
|---|---|---|
| A dependency at a git host | **It does not resolve and does not build** | Chosen. No admission rule can judge it: no publish time, no release history, no report feed. G0 already refuses a lock entry with such an address |
| | Fetch it through the pipeline's git path | Not measured; a possible later exception, one commit at a time, by an operator |
| What a resolver on the operator's machine may reach | **The loopback only, enforced by the operating system's sandbox** | Chosen. A test shows that another address is refused |
| | A client setting | A client has several ways out: registry, git, plain addresses. A setting covers the ones we thought of |

## Decision

1. A project that needs a package from a git host or a plain address can't be resolved or built in the factory. M4 counts
   it as "does not resolve", with its own reason, and leaves it out of the shares that say what the cooldown does.
2. Every package manager the measurement scripts start on this machine runs in a sandbox that reaches the loopback only.
3. All 384 resolutions were done again in that sandbox. 368 are the same, package by package. The other 16 are one
   project, at four dates and four cooldowns, and now stop at the git dependency.
4. M10's projects are chosen from the ones that resolve in the sandbox.

## Consequences

- One of the twelve npm projects can't use the factory as designed, for a tool it only needs in development.
- The agent sees a git or network error, not a refusal code: the request never reaches the mirror. Case 54 covers that
  the route is closed; nothing tells the agent why.
- Measurements signed earlier the same day on the old resolutions were not committed. They were made again.

## Re-evaluate when

A repository the factory should work on needs such a dependency.
