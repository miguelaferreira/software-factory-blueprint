#!/bin/sh
# OPERATOR STEP (P20, "Operator steps"). Run by the operator, never by an automated suite or an agent.
#
# One session of 45 to 60 minutes on the real clock: two factories (yours, and a second one from a fresh clone of
# this repository), a scratch state seeded with your two presence keys, and a walk through: a request you confirm,
# two pulls (one kept, one rolled back), three requests that need two signatures, a request left pending while the
# Mac sleeps, and a release with a planted fault that its self-test refuses. Every signature is a real touch.
# Commit your work first: the second factory is a clone of the committed branch.
#
#   host/p20/operator-session.sh --dry-run --key <handle> --second-key <handle>    say what it would do
#   host/p20/operator-session.sh --key <handle> --second-key <handle> [--operator <id>]
#
# <handle> is the key handle host/p18/create-presence-key.sh made; the second one comes from
# host/p20/create-second-key.sh. Afterwards the script writes the signed record of M3 to M6.
. "$(dirname "$0")/common.sh"
KEY=""; SECOND=""; OPERATOR="miguel"
while [ $# -gt 0 ]; do
    case "$1" in
        --dry-run) DRY=1 ;;
        --key) KEY="$2"; shift ;;
        --second-key) SECOND="$2"; shift ;;
        --operator) OPERATOR="$2"; shift ;;
        *) say "unknown argument: $1"; exit 64 ;;
    esac
    shift
done
[ -n "$KEY" ] && [ -n "$SECOND" ] || { say "usage: $0 [--dry-run] --key <handle> --second-key <handle> [--operator <id>]"; exit 64; }
if [ "$DRY" -eq 1 ]; then
    say "Would run, in order:"
    say "  python -m p20.opsession prepare --operator $OPERATOR --key $KEY --second-key $SECOND"
    say "      (a scratch confirmation state seeded with both keys, a work state, a fresh clone for the second factory; no key is asked)"
    say "  python -m p20.opsession run --session <the folder prepare printed>"
    say "      (starts both schedulers; you type: factory confirm <code>, B: factory confirm <code>, factory sync, B: factory sync;"
    say "       10 touches in all; at step 6 you put the Mac to sleep for 3 to 5 minutes)"
    say "  python -m p20.opsession report --session <folder>    (the signed record of M3 to M6)"
    exit 0
fi
[ -f "$KEY.pub" ] && [ -f "$SECOND.pub" ] || { say "A key handle is missing its .pub file. STOP."; exit 2; }
SESSION="$(py -m p20.opsession prepare --operator "$OPERATOR" --key "$KEY" --second-key "$SECOND" | tee /dev/stderr | awk '/^Prepared: /{print $2}')"
[ -n "$SESSION" ] || { say "The session was not prepared. STOP."; exit 2; }
py -m p20.opsession run --session "$SESSION"
py -m p20.opsession report --session "$SESSION"
