#!/bin/sh
# OPERATOR STEP (P18, M1, decision record 0098 point 4). Run by the operator, never by an automated suite or an agent.
#
# M1 found that the confirmation key's signatures always read flags 0x21 and counter 1. This probe asks whether those
# values say anything about your finger: it makes a SECOND Secure Enclave key with NO protection, under its own label,
# signs three times with it, records what the signatures say, and deletes that key again. The confirmation key is not
# changed and not used. About 2 minutes.
#
#   host/p18/m1-unprotected-probe.sh --dry-run    show the commands, run nothing
#   host/p18/m1-unprotected-probe.sh              run the probe
#
# The commands have not been run by the session that wrote this script. If one fails, the script stops with the
# tool's own error, deletes the probe key if it made one, and records nothing.
. "$(dirname "$0")/common.sh"
for arg in "$@"; do
    case "$arg" in
        --dry-run) DRY=1 ;;
        *) say "unknown argument: $arg"; exit 64 ;;
    esac
done
LABEL="factory-m1-unprotected-probe"
SSH_KEYGEN=/usr/bin/ssh-keygen
PROVIDER=/usr/lib/ssh-keychain.dylib
[ "$(uname -s)" = "Darwin" ] || { say "This script is for macOS."; exit 2; }
[ -x "$SSH_KEYGEN" ] && [ -f "$PROVIDER" ] || { say "macOS's own OpenSSH or its key provider is missing: $SSH_KEYGEN, $PROVIDER"; exit 2; }

if [ "$DRY" -eq 1 ]; then
    say "+ sc_auth create-ctk-identity -l $LABEL -k p-256-ne -t none"
    say "+ (cd <a temporary folder> && SSH_SK_PROVIDER=$PROVIDER $SSH_KEYGEN -w $PROVIDER -K -N \"\")"
    say "+ python -m p18.m1 --unprotected-probe --key <the probe key's handle>"
    say "+ sc_auth delete-ctk-identity -h <the probe key's hash>"
    py -m p18.m1 --dry-run --unprotected-probe
    exit 0
fi

hash_of() {  # the probe identity's hash as `sc_auth delete-ctk-identity` takes it, or nothing
    sc_auth list-ctk-identities | awk -v label="$LABEL" '$4 == label {print $2}'
}
if [ -n "$(hash_of)" ]; then
    say "An identity labelled $LABEL exists already, left by an earlier run. Delete it first:"
    say "  sc_auth delete-ctk-identity -h $(hash_of | head -1)"
    exit 2
fi
WORK="$(mktemp -d "${TMPDIR:-/tmp}/factory-m1-probe.XXXXXX")"
chmod 700 "$WORK"
cleanup() {
    for hash in $(hash_of); do
        say "+ sc_auth delete-ctk-identity -h $hash"
        sc_auth delete-ctk-identity -h "$hash" || say "COULD NOT DELETE the probe key. Delete it by hand with the command above."
    done
    rm -rf "$WORK"
}
trap cleanup EXIT

say "1. A second Secure Enclave key with NO protection, labelled $LABEL."
run sc_auth create-ctk-identity -l "$LABEL" -k p-256-ne -t none
LINE="$(sc_auth list-ctk-identities -t ssh | awk -v label="$LABEL" '$4 == label')"
say "  $LINE"
[ "$(printf '%s\n' "$LINE" | awk '{print $3}')" = "none" ] || { say "The probe key's protection is not 'none'. STOP."; exit 2; }
FINGERPRINT="$(printf '%s\n' "$LINE" | awk '{print $2}')"

say ""
say "2. Its handle, in a temporary folder. ssh-keygen asks for an authenticator PIN and may ask for a touch; it"
say "   downloads the handle of every enclave key, the confirmation key's included (a handle is not a secret)."
(cd "$WORK" && SSH_SK_PROVIDER="$PROVIDER" "$SSH_KEYGEN" -w "$PROVIDER" -K -N "")
HANDLE=""
for pub in "$WORK"/*.pub; do
    [ -f "$pub" ] || continue
    if [ "$("$SSH_KEYGEN" -l -f "$pub" | awk '{print $2}')" = "$FINGERPRINT" ]; then HANDLE="${pub%.pub}"; fi
done
[ -n "$HANDLE" ] || { say "No downloaded handle matches the probe key's fingerprint $FINGERPRINT. STOP."; exit 2; }

say ""
say "3. Three signatures with the probe key."
py -m p18.m1 --unprotected-probe --key "$HANDLE"

say ""
say "4. The probe key is deleted now."
