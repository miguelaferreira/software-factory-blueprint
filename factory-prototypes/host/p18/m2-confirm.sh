#!/bin/sh
# OPERATOR STEP (P18, M2). Run by the operator, never by an automated suite or an agent.
#
# M2, the short second round (decision record 0105 point 9): five Red Zone requests, one after the other. Read each
# as you would a real one, then sign it (one touch) or refuse it. A request that weakens is signed by typing the number
# of weakenings it lists; the prompt does not print that number. After each, the script asks you to name one thing the
# change would let through, or to say none: your answer is recorded beside what the request showed. It records the
# time from the request being shown to your decision. About 15 minutes.
#
# The first round (ten requests, 19 December 2026) is `--round first`.
#
# The requests are built in exercise state repositories under .factory/p18/m2, seeded with your real key. They
# are real requests and your signatures are real, but none of them is the real factory state, so nothing you
# confirm here weakens the factory. Some of them deserve a no.
#
# The replays for the weakening requests must have been prepared at this commit (`make p18-m2-prepare`); the
# script stops and says so if they were not. It never starts a replay itself.
#
#   host/p18/m2-confirm.sh --dry-run                           print the requests; sign and record nothing
#   host/p18/m2-confirm.sh --key <handle> --operator <id>
. "$(dirname "$0")/common.sh"
py -m p18.m2 run "$@"
