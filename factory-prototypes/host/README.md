# Host firewall layer for Apple container cells

On Apple `container`, a cell's network reaches every port your Mac listens
on. Normally the in-cell guard closes them, but the guard runs on the cell's
own kernel. If an agent ever got past that kernel, it would see the services
on your machine. On the reference Mac that was DNS (53), AirPlay (5000,
7000) and rapportd (59094). `cell-firewall.sh` adds a rule on the Mac itself
so that cells reach only the factory's three ports, whatever happens inside
the cell, over IPv4 and over IPv6 link-local, even if the cell forges its
source address (decisions 0018, 0020 and 0022). If other software on your Mac
runs virtual machines on vmnet bridges numbered 101 to 199, they reach only
the factory's ports while it is installed; the range is in
`shared/factory/host_network.json`.

After pulling a change to the script or to `shared/factory/host_network.json`,
install it again: the factory reports an older installation as stale, and
`REQUIRE_HOST_FIREWALL=1` refuses to run with one.

**You run it, with `sudo`. The factory, its tests and its agents never do.**
Changing it is a Red Zone change: it goes through the normal confirmed
factory change, like any edit to the factory itself.

## Once per boot

```bash
sudo host/cell-firewall.sh install
```

It loads one packet-filter anchor, `com.apple/100.factory.cells`. Cells in
the factory's range (`shared/factory/host_network.json`) may then reach only:

- TCP 18080 (model gateway)
- TCP 18081 (broker)
- UDP 15353 (DNS sink)
- UDP 15354 (the test user's DNS sink, 0024; the cell's guard lets only that user reach it)

Everything else they send to the Mac is refused and logged.

What it does not touch: `/etc/pf.conf` and every other rule. If pf was off,
it switches pf on with its own reference; `uninstall` releases that
reference, so pf ends up on or off exactly as before.

Running `install` again changes nothing if the installed copy is current.
If the config or the script changed, it reloads the rules.

The rule does not survive a reboot. After one, `make p1-stub` and
`make p1-real` warn that it is missing. With `REQUIRE_HOST_FIREWALL=1` they
refuse to run. Run `install` again.

## Other commands

| Command | What it does |
|---|---|
| `sudo host/cell-firewall.sh install --dry-run` | Prints what install would run, changes nothing |
| `host/cell-firewall.sh status` | Says whether the installed copy matches the repository (exit 0 if it does). With `sudo` it also checks the loaded rules |
| `sudo host/cell-firewall.sh log 300` | Shows blocked packets for 300 seconds |
| `sudo host/cell-firewall.sh uninstall` | Removes the rules and the table, releases the pf reference, removes `pflog0` if install created it |
| `host/cell-firewall.sh rules` | Prints the rules it would load |

After `uninstall`, macOS keeps the empty anchor's name in `pfctl -s Anchors`
until the next reboot. `pfctl` cannot delete it. It holds no rules and
filters nothing.

## Checking it

```bash
make p1-host-exposure                                   # before: lists what a cell reaches
FACTORY_EXPECT_HOST_FIREWALL=1 FACTORY_HOST_EXPOSURE_LABEL=after make p1-host-exposure
```

The second run fails if a cell reaches anything beyond the three ports.

Notes from the reference Mac (macOS 27.2.1):

- pf was already on, held by the system (internet sharing and the container
  runtime's networks). Install added a reference; uninstall released only
  that one.
- `pfctl -f` prints a warning about flushing the main ruleset. With `-a`,
  only the factory's anchor is loaded.
- `netstat` printed nothing when started from `make` or Homebrew's Python,
  so the exposure test scans every TCP port from inside the cell rather than
  trusting the host's own list. Under `make` the scan still works, but the
  record can't name the services.

Only macOS versions listed in `host_network.json` are accepted; the script
refuses to run on any other.

# Red Zone confirmation: the operator's steps (P18)

The scripts in `host/p18/` need your finger. **You run them. The factory, its
tests and its agents never do**, and none of them has a mode that fakes a
touch. Each takes `--dry-run`, which prints what it would do.

| Step | Script | What it does |
|---|---|---|
| 1 | `host/p18/create-presence-key.sh` | Creates a Secure Enclave key that asks for your fingerprint on every signature (and, with `--fido2`, a key on a FIDO2 security key). Prints the fingerprints: write them down. Saves what macOS says protects the key beside its handle; run again, it creates nothing and only saves that line |
| 2 | `host/p18/m1-presence.sh --key <handle>` | M1: 20 signatures in a row and questions about what you saw. About 15 minutes |
| 2b | `host/p18/m1-unprotected-probe.sh` | M1, record 0098: makes a second enclave key with no protection, signs three times, records what the signatures say, deletes that key. About 2 minutes |
| 3 | `host/p18/seed-state.sh --key <handle> --operator <id>` | Makes the first commit of the real factory state repository, with you as its operator. Prints the seed commit: write it down outside this machine |
| 4 | `host/p18/m2-confirm.sh --key <handle> --operator <id>` | M2, the short second round: five requests to sign or refuse, in exercise state repositories. About 15 minutes. `--round first` is the first round of ten |
| 5 | `host/p18/m1-presence.sh --key <handle> --background-only` | M1's one step that the first run did not measure: a signature asked by a job outside your GUI session. About 5 minutes |

When they are needed, not in order:

| Script | When | What it does |
|---|---|---|
| `host/p18/reinstall-hooks.sh` | After a release that changes the verifier or a hook is applied. Until then the installed hook refuses every push and says why | Puts the state repository's hook in place from the active release |
| `host/p18/reseed-state.sh --key <handle> --operator <id> --note "why"` | After a release that changes how a request is computed or shown; to move the state to SHA-256; after losing every key | Makes a new seed by hand that replaces the state in force. The old repository is moved aside and kept. Write the new seed commit down |

`make p18-operator` lists them with their `make` names. Day to day, a change
to the gates or to the factory is `make p18-request`, then
`make p18-confirm REQUEST=<code> KEY=<handle> OPERATOR=<id>`. A change to the
operator list or the Red Zone list is
`python -m p18.cli request-list --kind operators|red-zones <file>`.

If you lose a key: [operator-key-loss.md](operator-key-loss.md). Print it.
