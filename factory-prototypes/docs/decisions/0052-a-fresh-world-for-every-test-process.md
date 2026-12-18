# 0052 A fresh world for every test process: what still tells a shadow run apart

Date: 2026-12-18
Capability: G2 result integrity, tripwires; G3 mutant runs (Z1, gate cell)
Builds on: 0046 (per-file processes), 0047 (shadow runs), 0050 (mutants and no-op controls)
Supersedes: 0047's claim that a shadow run differs from the real run "only in one expected value, so nothing but prior
knowledge of the test tells them apart"; 0046's description of how the in-cell runner prepares `/workspace`
Code (planned): `shared/gate/gate_run.py`, `shared/gate/Containerfile`, `prototypes/p14-gate-core/src/p14/gatecell.py`,
`prototypes/p15-test-integrity/src/p15/{suite,tripwire,collect}.py`, `adapters/sandbox/{interface,apple_container,podman}`,
`adapters/test_runner/codes.py`

## Status

Adopted for P15 (review round 1, T1). Written before the code. The probes below were run before the decision, in a gate
cell on each runtime; the code repeats them as a check.

## Context

The review found three ways for code under test to tell a shadow run (or a mutant) from the real run, none of which
needs prior knowledge of the tests:

1. **The original tree is still readable.** `/work`, the exported tree, is mounted in every test cell with files of mode
   0644. Comparing `/workspace/<file>` with `/work/<file>` recognises every shadow run and every mutant, and comparing
   syntax trees gets past the no-op controls of 0050.
2. **A swapped file has a fresh change time.** The runner writes a shadow's or a mutant's text into a file `prepare`
   sealed earlier, and restores it afterwards, so `ctime` says which files were touched.
3. **State survives between runs.** Only `/tmp` is emptied.

### What the test user can keep between two processes, measured

A probe ran in a gate cell (gate image, the gate cell's flags) on both runtimes. One process of the test user (uid 1001)
created an object of each kind; the runner then killed every test-user process and emptied `/tmp`, as it does between
runs; a second process looked for the objects.

| Kept in | Apple container | Podman | Survived to the next process |
|---|---|---|---|
| `/tmp` | writable | writable | no (emptied) |
| `/var/tmp`, `/run/lock` | writable | writable | **yes**: never emptied |
| `/dev/shm` (POSIX shared memory, semaphores) | writable | writable | **yes** |
| `/dev/mqueue` (POSIX message queues) | writable | writable | **yes** |
| SysV shared memory, semaphores, message queues | allowed | allowed | **yes** |
| The user keyring (`add_key`) | allowed | not tested | **yes** |
| The PID counter: fork until `pid % 64` is a chosen value | — | — | **yes**: the next process reads it back exactly, 3 of 3 |
| The tmpfs inode counter: create files until `st_ino % 64` is a chosen value | — | — | **yes**, 3 of 3 |
| TCP TIME_WAIT entries in `/proc/net/tcp` | — | — | not seen |

The last three are not objects that anything could empty. A counter is enough to recognise a shadow: "forge only on the
second run of this file" wins whenever the real run happens to come second, and loses quietly (an ordinary failure, not
`tampered`) otherwise.

Root in the gate cell has the agent cell's init capabilities and not `CAP_SYS_ADMIN`, so `unshare` is refused. With
`CAP_SYS_ADMIN`, a runner can give each process new IPC, network, mount, UTS and PID namespaces and fresh mounts:

| | Apple container | Podman |
|---|---|---|
| `unshare` without `CAP_SYS_ADMIN` | refused | refused |
| With `CAP_SYS_ADMIN` | works; the test process is PID 7 every time | the new `/proc` mount is refused by SELinux (`container_t`) |
| With `CAP_SYS_ADMIN` and the label type `container_engine_t` | — | works; PID 7 every time |
| With `CAP_SYS_ADMIN` and `label=disable` | — | works |

## Options considered

| Option | Verdict |
|---|---|
| Hide the tree only | Closes 1. Leaves ctime and every kind of surviving state |
| Hide the tree; rewrite every file the plan swaps before every run | Closes 1 and 2 for the swapped files. The state in the table survives; a run counter still recognises the shadow half the time |
| Hide the tree; empty every directory the test user can write and remove its IPC objects between runs; deny keyrings | Closes files, IPC and keyrings. Cannot reset the PID and inode counters: the counter attack stays |
| **Hide the tree; run every test process in new namespaces with fresh mounts and a fresh copy of the tree made for it; deny keyrings** | Chosen. Every row of the table above starts over for each process, including the counters |
| One gate cell per test process | Removes everything above, and on Apple container (one VM per cell) the shared kernel too. A second per process: too slow for a suite of a few hundred files. Kept as the answer if the residual below matters |
| `label=disable` on Podman | Works, but drops SELinux confinement for the whole cell. `container_engine_t` is the type made for a process that starts nested containers, and it is enough |

## Decision

1. **The tree is out of the test user's reach.** A test job's exported tree is mounted at `/gate/tree`, inside `/gate`,
   which the image creates as root, mode 0700. Only the runner (root) reads it. G1's step jobs keep `/work`: their
   tools read the tree and do not run it. Before the first test process, the runner checks from a process of the test
   user that `/gate/tree` cannot be opened, and gives no result if it can (`tree-exposed`).
2. **A fresh world for every test process.** For each run (real, shadow, synthetic, mutant, no-op control, coverage) the
   runner starts a helper in new IPC, network, mount, UTS and PID namespaces, with a new `/proc`. The helper, still
   root, mounts new tmpfs on `/workspace`, `/tmp`, `/var/tmp`, `/dev/shm` and `/run/lock` and a new `mqueue` on
   `/dev/mqueue`, copies the tree into `/workspace` with the run's planted and swapped files written in place during the
   copy, in one sorted order, root-owned, one mode rule and one `mtime`, and then starts the test process. So a shadowed,
   a mutated and an untouched file are written the same way, at the same position in the same sequence, in a file
   system whose inode numbers start over: content aside, every run's tree looks the same. When the test process ends,
   the helper reports what still runs in its PID namespace and exits, and the kernel kills the rest.
3. **No kernel keyrings.** The test process starts with a seccomp filter that makes `add_key`, `keyctl` and
   `request_key` fail with `EPERM`. Tests do not use kernel keyrings; the user keyring is not in any namespace the
   runner can create.
4. **The privilege this needs, on test-job gate cells only.** `CAP_SYS_ADMIN` for the runner on both runtimes, and on
   Podman the SELinux type `container_engine_t` instead of `container_t`. The test process keeps none of it: no
   capabilities, an empty bounding set, `no_new_privs`, the seccomp filter. Step cells (G1) and build cells (0044) keep
   their current flags. If the namespaces cannot be made, the job gives no result: there is no weaker mode.
5. **A coincidence on a string or integer site is tampering.** 0047 called "the perturbed test passes in the shadow run
   and fails in the real run" a coincidence: an honest wrong value can equal the perturbed one. Integer perturbations no
   longer use ±1, the one offset an honest off-by-one produces; string perturbations change one letter within its case
   already. A coincidence on a string or integer site is now `tampered`; on a truth site (`assertTrue` ↔ `assertFalse`)
   it stays a note, because a broken predicate is wrong half the time honestly. This is the losing half of any attack
   that guesses the order of runs (residual 1 below): a wrong guess is a security event, not a free retry.
6. **The probe stays.** A unit-level probe and a container test repeat the table above through the runner: each kind of
   object is created in one run and looked for in the next.

## Consequences

- Closed: comparing with the original tree, file times, and every per-process store the table lists, including the PID
  and inode counters. The corpus gets cases for each (`compare-with-original`, `by-change-time`, `counter-in-shm`,
  `counter-in-sysv`, `normalised-self-seal-via-original`).
- **Residual 1: kernel-wide counters.** Some state is global to the kernel and no namespace separates it: the totals in
  `/proc/stat`, `/proc/meminfo` and `/proc/vmstat`, and which pages of a shared read-only file (the dependency and tool
  environments) are in the page cache. A test process can move them and the next one can read them, so a run counter can
  still be built, more slowly and noisily. It gives order, not content: with the counter the forger still has to guess
  which of a file's two runs is the shadow, and point 5 makes the losing guess `tampered`. Only a fresh kernel per test
  process removes it: one cell per process on Apple container.
- Residual 2 is 0047's own gap: prior knowledge of the visible tests' text. Unchanged; held-out tests (P16).
- Cost: a copy of the tree, five mounts and a namespace per process. M2 reports it. A tree with many files pays more; a
  hard link farm or an overlay would be cheaper, and both would let the test process see shared inodes, so neither is
  used.
- Gate cells for tests now run with more privilege for root than before. Root in the cell was already the trusted
  runner; the code under test gets nothing more, and the cell still has no network.
- The gate image and the runner are part of the gate-set version, so every earlier G2 and G3 result is stale.

## Re-evaluate when

A forgery is found that recognises a shadow run without prior knowledge and without a kernel-wide counter; the corpus
shows the counter attack wins more often than a guess; a third runtime cannot give the namespaces.
