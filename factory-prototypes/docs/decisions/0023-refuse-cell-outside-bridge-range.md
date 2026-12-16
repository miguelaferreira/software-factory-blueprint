# 0023 Refuse a cell whose host bridge is outside the firewall's range

Date: 2026-12-16
Capability: cell egress enforcement (Z1)
Supersedes: 0022's consequence that "the factory does not yet refuse to run a
cell outside the range". The rest of 0022 stands.
Code: `shared/cell/cell-init.sh` (start gate), `shared/factory/orchestrator.py`
(`_bridge_allowed`, `_release`), `adapters/sandbox/*/adapter.py`
(`has_host_bridge`, `host_bridge`), `shared/factory/host_firewall.py`
(`bridge_for`, `bridge_in_range`)
Evidence (`docs/measurements/p1-containment/`): the stub suite records at commit
1856877 (Apple container 13/13 with `REQUIRE_HOST_FIREWALL=1`; Podman 12/12,
with the new test skipped), and the image rebuild records
`20261216T165956Z-image-rebuild-apple-container.json` and
`20261216T170210Z-image-rebuild-podman.json`.

## Status

Adopted for P1.

## Context

0022 makes the host firewall hold against a forged source only for cells on
`bridge101` to `bridge199`. A cell on any other bridge would have only the
source-address rules, which a forged source gets past. vmnet creates a
network's bridge only when the first cell attaches to it, so the bridge can't
be checked before the cell starts.

## Options considered

1. **Check the bridge after the cell starts and kill it if it's outside the
   range.** This races the agent: cell-init runs the agent about a second
   after the start.
2. **Make the cell wait at a gate after the guard and harness checks, and
   release it from outside once its bridge has been checked.** No race.
3. **Attach a placeholder cell first, to make vmnet create the bridge, then
   check it and start the real cell.** This costs a second cell per run, and
   the real cell isn't guaranteed the same bridge.

## Decision

Option 2.

- cell-init waits until `/run/factory-start` exists, then runs the agent. It
  waits on both the guard-on and guard-off paths, after the guard is set up and
  the harness is checked. The factory creates that file as root, from outside
  the cell. The agent hasn't run yet, so it can't create the file itself. If no
  release comes within 60 seconds, the cell exits.
- After the start, the orchestrator asks the adapter for the cell's host
  bridge. Apple container gives the interface holding the network's gateway
  address. Podman gives none, because its cells sit behind a relay (0010). The
  bridge's name goes in the `cell-started` ledger event, which now comes after
  the start.
- If the bridge is outside the range in `host_network.json`, the orchestrator
  logs `bridge-out-of-range`. With `REQUIRE_HOST_FIREWALL=1` it kills the cell
  instead of releasing it. Without that setting it warns and releases the cell.

## Results

- **Narrowed range** (only `bridge199`, set by a stub test): the cell landed on
  `bridge101`. The factory logged `bridge-out-of-range` and killed the cell
  0.8 s after it was created, before it reported ready. Nothing from inside the
  cell reached the ledger, and the teardown was clean.
- **Normal range:** all 12 cells of the Apple container stub suite were on
  `bridge101`, inside the range, and none was refused. The suite passed 13/13
  with the firewall required. Podman passed 12/12, with the new test skipped.
- **Image:** changing cell-init changed the image. Each runtime still builds it
  to the same digest twice.

## Consequences

- No agent runs in a cell the factory hasn't released. Release costs one
  `exec` per run.
- An operator who sets `REQUIRE_HOST_FIREWALL=1` gets cells only on bridges
  the firewall covers. Without the setting, an out-of-range bridge is warned
  about and recorded, but the cell runs.
- The start gate is a seam for any future check that must happen after the
  start but before the agent runs.

## Re-evaluate when

- vmnet creates bridges at network creation, or lets the factory choose the
  bridge's name. The check could then happen before the start.
