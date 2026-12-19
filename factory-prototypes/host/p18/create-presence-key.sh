#!/bin/sh
# OPERATOR STEP (P18, decision record 0065). Run by the operator, never by an automated suite or an agent.
#
# Creates the key that signs Red Zone confirmations:
#   * a Secure Enclave key, made with macOS's own tools, that needs your fingerprint for every signature;
#   * with --fido2, also a key on a FIDO2 security key you have plugged in (needs Homebrew's OpenSSH).
# It prints each key's fingerprint. Write it down: you compare it with what the seed and every later
# operator-list request show (0065 point 5).
#
#   host/p18/create-presence-key.sh --dry-run     show the commands, run nothing
#   host/p18/create-presence-key.sh               create the Secure Enclave key; run again, it creates nothing new
#                                                 and only writes the enrolment line (0073)
#   host/p18/create-presence-key.sh --fido2       create a FIDO2 key as well
#
# The Secure Enclave commands below are the documented ones (`sc_auth create-ctk-identity`, the ssh-keychain
# provider). The session that wrote this script cannot touch, so it never ran them; the operator ran them on
# 2026-12-18 (macOS 27.2.1, OpenSSH_10.5p1) and they made the key. If one fails, the script stops with the
# tool's own error; nothing is faked.
. "$(dirname "$0")/common.sh"
FIDO2=0
for arg in "$@"; do
    case "$arg" in
        --dry-run) DRY=1 ;;
        --fido2) FIDO2=1 ;;
        *) say "unknown argument: $arg"; exit 64 ;;
    esac
done
LABEL="factory-confirmation"
SSH_KEYGEN=/usr/bin/ssh-keygen
PROVIDER=/usr/lib/ssh-keychain.dylib

[ "$(uname -s)" = "Darwin" ] || { say "This script is for macOS."; exit 2; }
if ! bioutil -r 2>/dev/null | grep -q "Biometrics for unlock: 1"; then
    say "No Touch ID is enrolled for unlock on this machine. STOP and ask: P18's first key kind needs it (0065)."
    exit 2
fi
[ -x "$SSH_KEYGEN" ] && [ -f "$PROVIDER" ] || { say "macOS's own OpenSSH or its key provider is missing: $SSH_KEYGEN, $PROVIDER"; exit 2; }
say "OpenSSH: $(/usr/bin/ssh -V 2>&1)"

identity() {  # this label's line from the identity list, with the key's SSH fingerprint in column 2 and its protection in column 3
    sc_auth list-ctk-identities -t ssh | awk -v label="$LABEL" '$4 == label'
}

say ""
say "1. A Secure Enclave key that asks for your fingerprint each time it signs."
if [ "$DRY" -eq 0 ] && [ -n "$(identity)" ]; then
    say "An identity labelled $LABEL exists already: nothing is created."
else
    run sc_auth create-ctk-identity -l "$LABEL" -k p-256-ne -t bio
fi
run sc_auth list-ctk-identities

say ""
say "2. Its handle for OpenSSH, in $KEY_DIR (the handle is not a secret; the key never leaves the enclave)."
run mkdir -p "$KEY_DIR"
run chmod 700 "$KEY_DIR"
if [ "$DRY" -eq 0 ]; then
    [ "$(identity | wc -l | tr -d ' ')" = "1" ] || { say "Expected exactly one identity labelled $LABEL. STOP: look at the list above."; exit 2; }
    FINGERPRINT="$(identity | awk '{print $2}')"
    handle_of() {  # the handle in KEY_DIR whose public key has this fingerprint, or nothing
        for pub in "$KEY_DIR"/*.pub; do
            [ -f "$pub" ] || continue
            if [ "$("$SSH_KEYGEN" -l -f "$pub" | awk '{print $2}')" = "$1" ]; then printf '%s\n' "${pub%.pub}"; return 0; fi
        done
    }
    HANDLE="$(handle_of "$FINGERPRINT")"
    if [ -n "$HANDLE" ]; then
        say "The handle exists already: $HANDLE"
    else
        say "ssh-keygen now asks for an authenticator PIN and may ask for a touch."
        (cd "$KEY_DIR" && SSH_SK_PROVIDER="$PROVIDER" "$SSH_KEYGEN" -w "$PROVIDER" -K -N "")
        HANDLE="$(handle_of "$FINGERPRINT")"
        [ -n "$HANDLE" ] || { say "No handle in $KEY_DIR matches the identity's fingerprint $FINGERPRINT. STOP."; exit 2; }
    fi
else
    say "+ (cd $KEY_DIR && SSH_SK_PROVIDER=$PROVIDER $SSH_KEYGEN -w $PROVIDER -K -N \"\")"
fi

say ""
say "3. The enrolment line (0073): what macOS says protects this key, saved beside the handle. The verifier cannot"
say "   see it; the seed script reads it and refuses a key whose line does not say bio."
if [ "$DRY" -eq 0 ]; then
    PROTECTION="$(identity | awk '{print $3}')"
    if [ "$PROTECTION" != "bio" ]; then
        say "This key's protection is '$PROTECTION', not 'bio': it would sign without your finger. STOP. Nothing is saved."
        exit 2
    fi
    identity > "$HANDLE.enrolment"
    say "  $(cat "$HANDLE.enrolment")"
    say "  saved to $HANDLE.enrolment"
else
    say "+ sc_auth list-ctk-identities -t ssh   (this label's line is saved to <handle>.enrolment if it says bio)"
fi

if [ "$FIDO2" -eq 1 ]; then
    say ""
    say "3. A key on your FIDO2 security key. It asks for the key's PIN and a touch."
    BREW_KEYGEN=/opt/homebrew/bin/ssh-keygen
    [ -x "$BREW_KEYGEN" ] || { say "Homebrew's OpenSSH is not installed; Apple's has no FIDO support (0065)."; exit 2; }
    run "$BREW_KEYGEN" -t ed25519-sk -O resident -O verify-required -O "application=ssh:$LABEL" -N "" -f "$KEY_DIR/fido2_ed25519_sk"
fi

say ""
say "Keys and fingerprints (compare these with the seed and with every operator-list request):"
if [ "$DRY" -eq 0 ]; then
    for pub in "$KEY_DIR"/*.pub; do
        [ -f "$pub" ] || continue
        say "  handle: ${pub%.pub}"
        say "    $("$SSH_KEYGEN" -l -f "$pub")"
    done
    say "Next: make p18-m1 KEY=<handle> if M1 has not run for this key, then make p18-seed KEY=<handle> OPERATOR=<id>"
else
    say "  (dry run: no key was created)"
fi
