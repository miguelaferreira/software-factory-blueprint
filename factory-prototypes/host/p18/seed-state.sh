#!/bin/sh
# OPERATOR STEP (P18, decision record 0064 point 5). Run by the operator, never by an automated suite or an agent.
#
# Makes the first commit of the real factory state repository by hand: your operator list (one operator, the key
# you pass), the Red Zone list, and the release in force today (this checkout's tree). Then protects the branch.
# It prints the seed commit. WRITE IT DOWN outside this machine: every reader pins it, and it is what you compare
# if you ever doubt the state (0064).
#
#   host/p18/seed-state.sh --dry-run --key <handle> --operator <id>   print what would be committed
#   host/p18/seed-state.sh --key <handle> --operator <id> [--name "Your Name"]
#
# Before you run it without --dry-run: check that the fingerprint it prints is the one create-presence-key.sh
# printed. A process that swapped the key before this commit would own the state (0065 point 6).
# For a Secure Enclave key it also prints the enrolment line the key script saved, and stops if there is none or it
# does not say `bio` (0073): the verifier cannot tell a key made without protection from yours.
. "$(dirname "$0")/common.sh"
COMMIT="--commit"; KEY=""; OPERATOR=""; NAME=""
while [ $# -gt 0 ]; do
    case "$1" in
        --dry-run) COMMIT="" ;;
        --key) KEY="$2"; shift ;;
        --operator) OPERATOR="$2"; shift ;;
        --name) NAME="$2"; shift ;;
        *) say "unknown argument: $1"; exit 64 ;;
    esac
    shift
done
[ -n "$KEY" ] && [ -n "$OPERATOR" ] || { say "usage: $0 [--dry-run] --key <handle> --operator <id> [--name \"Your Name\"]"; exit 64; }
py -m p18.seed --key "$KEY" --operator "$OPERATOR" --name "${NAME:-$OPERATOR}" --enrolled "$(date +%Y-%m-%d)" $COMMIT
