# 0019 Reproducible cell image: pinned base, locked packages, one timestamp

Date: 2026-12-16
Capability: cell image supply (Z1), vetted-package path
Code: `shared/cell/Containerfile`, `shared/cell/lock/`, `shared/factory/cell_bom.py`,
`shared/factory/orchestrator.py`, `adapters/sandbox/*/adapter.py` (`build_image`),
`prototypes/p1-containment/src/p1/rebuild.py`, `make p1-image-rebuild`, `make p1-image-lock`
Evidence: `docs/measurements/p1-containment/20261216T100820Z-image-rebuild-apple-container.json`,
`docs/measurements/p1-containment/20261216T100935Z-image-rebuild-podman.json`,
`docs/measurements/p1-containment/20261216T101130Z-stub-apple-container.json`,
`docs/measurements/p1-containment/20261216T101149Z-stub-podman.json`

## Status

Adopted for P1 on both runtimes.

## Context

The cell image pulled `node:22-slim` by tag and installed its apt and npm
packages unpinned. Run manifests recorded the image digest, but nobody could
build that image again: the tag moves, apt takes whatever the mirror has
that day, and `npm install -g` resolves dependencies afresh. The pipeline
design asks for packages from a vetted path, and a record should name what
was in the cell.

## Options considered

1. **Pin versions in the Containerfile** (`apt-get install pkg=version`,
   `npm install -g pkg@version`). This pins only the packages named, not
   their dependencies. Debian mirrors drop superseded versions, so the build
   breaks after the next security update.
2. **Install from a fixed source and check the result against lock files.**
   apt reads the Debian snapshot archive at one moment, npm installs with
   `npm ci` from a package-lock, and the build fails if the installed set
   differs from the lock. This pins every transitive package and keeps
   working as long as snapshot.debian.org and the npm registry serve those
   files.
3. **A private mirror** holding the vetted packages. This is the L1+ design
   (the vetted mirror), and P1 has none.

## Decision

Option 2, together with fixed timestamps so that the same inputs give the
same digest.

- **Base:** `docker.io/library/node:22-slim@sha256:66cb8ef7…` (Debian
  bookworm, Node 22.23.5), the multi-arch index every earlier P1 record
  used.
- **apt:**
  - Installs from `snapshot.debian.org` at `20261123T000000Z`, the snapshot
    the base image itself was built from (its sources name it).
  - `shared/cell/lock/apt.lock` lists all 156 packages in the image as
    `name=version`. The build runs `diff` against it and fails on any
    difference.
  - `make p1-image-lock` regenerates the lock after a deliberate change.
  - `ripgrep` 13.0.0 is added here. OpenCode's glob and grep tools then
    find it rather than fetching it from github.com (0017).
- **npm:**
  - `shared/cell/lock/agents/` holds Claude Code 2.1.346 and OpenCode
    1.19.6. `shared/cell/lock/opencode-config/` holds OpenCode's plugin SDK.
    Both are installed with `npm ci`.
  - The agents now live in `/opt/agents`, with `claude` and `opencode`
    linked into `/usr/local/bin`. They are no longer npm globals.
  - A unit test keeps the locked versions equal to the adapters'
    `CLAUDE_CODE_VERSION` and `OPENCODE_VERSION`.
  - The two version build arguments are gone, so the lock files are the one
    place versions are set.
- **Bill of materials (BOM):**
  - The lock files are the BOM. The image carries a copy in `/factory/lock/`.
  - The image tag hashes the lock files.
  - Every run manifest records the BOM under `conditions.image.bom`: the
    base reference, the snapshot, each apt and npm version, and a sha256
    over the Containerfile and lock files.
- **Timestamps:**
  - Builds pass `SOURCE_DATE_EPOCH` set to the snapshot date (1795392000).
  - Apple container then clamps file times in the layers with BuildKit's
    exporter option `--output type=oci,rewrite-timestamp=true`. The CLI
    doesn't list that option, but passes it through. Podman uses
    `--source-date-epoch` with `--rewrite-timestamp`.
  - The build deletes what Node's compile cache (`/tmp/node-compile-cache`)
    and OpenCode's config warm-up (`/root/.local/…/opencode`) leave behind.
    Their contents differed from build to build.

## Results

**Before this change**, two clean builds on Apple container gave different
digests:

- Without fixed timestamps, every layer above the base differed.
- Comparing the layers file by file found only two kinds of content
  difference:
  - 555 files in Node's compile cache;
  - OpenCode's state database and a lock file from the warm-up.
- Everything else differed only in file times and the config's `created`
  stamps.
- `SOURCE_DATE_EPOCH` alone fixed the config times, but not the times in
  the layers.

**After this change**, each runtime built twice from scratch (`--no-cache`)
at commit 3cb6c65:

| Runtime | Digest, both builds | Seconds per build |
|---|---|---|
| Apple container 1.7.1 | `sha256:b466f4a43de4f30290201d7a0766a54c7a8f1c5999e651e23303318ccbabb4fb` | 102, 98 |
| Podman 6.2.1 | `sha256:bdddefe88f13f881a070b415d869de288a31ae01b854003cbf8e2da653befc94` | 38, 36 |

- On each runtime the digest is also the same as in builds made about 20
  minutes earlier while this was being developed.
- The two runtimes give different digests for the same inputs, because
  their builders package layers differently. Reproducibility holds per
  runtime.
- The stub suite then passed 12/12 on both runtimes at that commit. Each
  run used exactly the digest above, and its manifest carries the BOM
  (sha256 `a57990c18d23…`).

## Consequences

- A record's image can be rebuilt: check out its commit and build. The same
  runtime gives the same digest, as long as the base digest,
  snapshot.debian.org and the npm registry still serve the same files.
  Those three are outside the factory. At L1+ the vetted mirror (option 3)
  should hold them, and the lock files say what to put there.
- Changing a package becomes deliberate:
  - for apt: change the Containerfile or the snapshot, run
    `make p1-image-lock`, and review the diff;
  - for npm: change a `package.json`, regenerate its lock with
    `npm install --package-lock-only`, and keep the adapter's version
    constant equal (a unit test checks).
- Snapshots of `snapshot.debian.org` are served over plain HTTP. apt still
  checks every package against the archive's signed Release file, so a
  changed package would fail the build.
- OpenCode's harness noise from fetching ripgrep (0017) should now be gone.
  Only a rerun of OpenCode's calibration (about $0.50) can show that.
- Images built before this change keep their records, but cannot be
  rebuilt.

## Re-evaluate when

- the vetted mirror exists (option 3);
- a runtime's builder stops honouring the timestamp options, which
  `make p1-image-rebuild` would show;
- or the base image needs a security update: pick a new digest and
  snapshot, then regenerate the lock.
