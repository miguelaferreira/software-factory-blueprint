#!/bin/sh
# OPERATOR STEP (P18, M2). Run by the operator, never by an automated suite or an agent.
#
# Ten Red Zone requests of mixed kinds, one after the other. Read each as you would a real one, then sign it
# (one touch) or refuse it. After each, the script asks one question: did the request tell you what would get
# through? It records the time from the request being shown to your decision. About 45 minutes.
#
# The requests are built in exercise state repositories under .factory/p18/m2, seeded with your real key. They
# are real requests and your signatures are real, but none of them is the real factory state, so nothing you
# confirm here weakens the factory. Some of them deserve a no.
#
# The replays for the weakening requests must have been prepared at this commit (`make p18-m2-prepare`); the
# script stops and says so if they were not. It never starts a replay itself.
#
#   host/p18/m2-confirm.sh --dry-run                           print the ten requests; sign and record nothing
#   host/p18/m2-confirm.sh --key <handle> --operator <id>
. "$(dirname "$0")/common.sh"
py -m p18.m2 run "$@"
