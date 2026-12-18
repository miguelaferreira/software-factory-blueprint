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
#   host/p18/create-presence-key.sh               create the Secure Enclave key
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

say ""
say "1. A Secure Enclave key that asks for your fingerprint each time it signs."
run sc_auth create-ctk-identity -l "$LABEL" -k p-256-ne -t bio
run sc_auth list-ctk-identities

say ""
say "2. Its handle for OpenSSH, in $KEY_DIR (the handle is not a secret; the key never leaves the enclave)."
run mkdir -p "$KEY_DIR"
run chmod 700 "$KEY_DIR"
if [ "$DRY" -eq 0 ]; then
    (cd "$KEY_DIR" && SSH_SK_PROVIDER="$PROVIDER" "$SSH_KEYGEN" -w "$PROVIDER" -K -N "")
else
    say "+ (cd $KEY_DIR && SSH_SK_PROVIDER=$PROVIDER $SSH_KEYGEN -w $PROVIDER -K -N \"\")"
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
    say "Next: make p18-m1 KEY=<handle>"
else
    say "  (dry run: no key was created)"
fi
