#!/bin/sh
# OPERATOR STEP (P18, decision records 0089 and 0105). Run by the operator, never by an automated suite or an agent.
#
# Makes a NEW seed of the real factory state that replaces the one in force, by hand, as the first seed was made. The
# old state repository is not changed: it is moved aside and kept, and the new seed names its tip (`seed.json`).
#
# When this is the right step:
#   * a release changed how a request is computed or shown (the differ, its rules, the rendering, the verifier). The
#     verifier recomputes every earlier request with the code it has, so the history made under the old code no
#     longer verifies. A new seed is the operator vouching for the state by hand, as on day one;
#   * the state repository is to change its git object format (0105 point 4: SHA-256);
#   * every key is lost (host/operator-key-loss.md, which has the checks to make first).
#
# What it costs: the history before the new seed is no longer part of what readers verify. Releases confirmed before
# it are not rollback targets. Every reader must be pinned to the new seed: this script writes `.factory/state/pin.json`;
# a protected remote's `factory.stateSeed` is its administrator's to change.
#
#   host/p18/reseed-state.sh --dry-run --key <handle> --operator <id> --note "why"   print what would be committed
#   host/p18/reseed-state.sh --key <handle> --operator <id> --note "why" [--name "Your Name"]
#
# Before you run it without --dry-run: check the fingerprint it prints, as for seed-state.sh. Afterwards, WRITE THE NEW
# SEED COMMIT DOWN outside this machine and destroy the note with the old one.
. "$(dirname "$0")/common.sh"
KEY=""; OPERATOR=""; NAME=""; NOTE=""
while [ $# -gt 0 ]; do
    case "$1" in
        --dry-run) DRY=1 ;;
        --key) KEY="$2"; shift ;;
        --operator) OPERATOR="$2"; shift ;;
        --name) NAME="$2"; shift ;;
        --note) NOTE="$2"; shift ;;
        *) say "unknown argument: $1"; exit 64 ;;
    esac
    shift
done
[ -n "$KEY" ] && [ -n "$OPERATOR" ] && [ -n "$NOTE" ] || { say "usage: $0 [--dry-run] --key <handle> --operator <id> --note \"why\" [--name \"Your Name\"]"; exit 64; }
STATE="$FACTORY/.factory/state"
[ -d "$STATE/state.git" ] || { say "there is no factory state at $STATE to replace: host/p18/seed-state.sh makes the first one"; exit 66; }
OLD_TIP="$(git --git-dir "$STATE/state.git" rev-parse --verify refs/heads/state)"
ASIDE="$FACTORY/.factory/state-superseded-$(date +%Y%m%dT%H%M%S)"
say "The state in force now ends at $OLD_TIP."
say "It is kept, unchanged, at $ASIDE."
if [ "$DRY" -eq 1 ]; then
    py -m p18.seed --key "$KEY" --operator "$OPERATOR" --name "${NAME:-$OPERATOR}" --enrolled "$(date +%Y-%m-%d)" --supersedes "$OLD_TIP" --note "$NOTE"
    exit 0
fi
run mv "$STATE" "$ASIDE"
py -m p18.seed --key "$KEY" --operator "$OPERATOR" --name "${NAME:-$OPERATOR}" --enrolled "$(date +%Y-%m-%d)" --supersedes "$OLD_TIP" --note "$NOTE" --commit
