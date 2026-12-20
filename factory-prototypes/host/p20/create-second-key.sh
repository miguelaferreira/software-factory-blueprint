#!/bin/sh
# OPERATOR STEP (P20). Run by the operator, never by an automated suite or an agent.
#
# The operator session has three requests that need two signatures, the second given from a fresh clone that stands
# in for a second operator's factory. One operator cannot sign twice (P18, case 26), so the session needs a second
# presence key. This makes a second Secure Enclave key with the same commands as host/p18/create-presence-key.sh,
# under the label factory-confirmation-second. It is listed only in the session's own scratch state.
#
#   host/p20/create-second-key.sh --dry-run    show the commands, run nothing
#   host/p20/create-second-key.sh              create the key (asks for your fingerprint) and print its handle
. "$(dirname "$0")/common.sh"
[ "${1:-}" = "--dry-run" ] && DRY=1
LABEL="factory-confirmation-second"
SECOND_DIR="$KEY_DIR/second"
SSH_KEYGEN=/usr/bin/ssh-keygen
PROVIDER=/usr/lib/ssh-keychain.dylib
[ "$(uname -s)" = "Darwin" ] || { say "This script is for macOS."; exit 2; }
identity() { sc_auth list-ctk-identities -t ssh | awk -v label="$LABEL" '$4 == label'; }
if [ "$DRY" -eq 0 ] && [ -n "$(identity)" ]; then
    say "An identity labelled $LABEL exists already: nothing is created."
else
    run sc_auth create-ctk-identity -l "$LABEL" -k p-256-ne -t bio
fi
run mkdir -p "$SECOND_DIR"
run chmod 700 "$SECOND_DIR"
if [ "$DRY" -eq 1 ]; then
    say "+ (cd $SECOND_DIR && SSH_SK_PROVIDER=$PROVIDER $SSH_KEYGEN -w $PROVIDER -K -N \"\")   then keep the handle whose fingerprint is the new identity's"
    exit 0
fi
[ "$(identity | wc -l | tr -d ' ')" = "1" ] || { say "Expected exactly one identity labelled $LABEL. STOP."; exit 2; }
[ "$(identity | awk '{print $3}')" = "bio" ] || { say "The new key's protection is not 'bio'. STOP."; exit 2; }
FINGERPRINT="$(identity | awk '{print $2}')"
say "ssh-keygen now exports the handles of your enclave keys into $SECOND_DIR; it may ask for a touch."
(cd "$SECOND_DIR" && SSH_SK_PROVIDER="$PROVIDER" "$SSH_KEYGEN" -w "$PROVIDER" -K -N "")
for pub in "$SECOND_DIR"/*.pub; do
    if [ "$("$SSH_KEYGEN" -l -f "$pub" | awk '{print $2}')" = "$FINGERPRINT" ]; then
        identity > "${pub%.pub}.enrolment"
        say "The second key's handle: ${pub%.pub}"
        say "  $("$SSH_KEYGEN" -l -f "$pub")"
        exit 0
    fi
done
say "No exported handle matches the new identity's fingerprint $FINGERPRINT. STOP."
exit 2
