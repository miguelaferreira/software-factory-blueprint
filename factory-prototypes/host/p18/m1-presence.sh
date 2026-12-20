#!/bin/sh
# OPERATOR STEP (P18, M1). Run by the operator, never by an automated suite or an agent.
#
# Signs a fixed set of messages with your presence key and asks you what you saw: 20 signatures in a row, a
# second signature right after a touch, a signature through an ssh-agent, a signature asked by a background
# job outside your GUI session, and what the prompt shows. About 15 minutes. The answers are yours; the
# script writes them, with the timings, flags and counters it read, to a signed measurement record.
#
#   host/p18/m1-presence.sh --dry-run                        walk the steps with a software key; records nothing
#   host/p18/m1-presence.sh --key <handle>                   the Secure Enclave key
#   host/p18/m1-presence.sh --key <handle> --provider fido2  a FIDO2 key
#   host/p18/m1-presence.sh --key <handle> --background-only only the background-job step (about 5 minutes; 0105 point 9)
. "$(dirname "$0")/common.sh"
py -m p18.m1 "$@"
