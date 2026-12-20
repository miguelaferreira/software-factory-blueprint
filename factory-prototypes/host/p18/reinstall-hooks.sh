#!/bin/sh
# OPERATOR STEP (P18, decision record 0105 point 2). Run by the operator, never by an automated suite or an agent.
#
# After a release that changes the verifier's modules or a hook is applied, the hook that is installed refuses every
# push with `hook-code-not-the-active-releases`: it will not judge with code that is no longer the confirmed release's.
# This puts the hook and the modules it carries in place from the bytes of the active release, as the state holds them.
#
# On a real git host this is the administrator's step, done with a credential the factory does not hold. Here the
# hook is a local file, which is gap G2 (0094).
#
# A protected product remote has a hook of its own, with the same check. Whoever administers that remote reinstalls
# it from the same release (`LocalBare.reinstall` for the local stand-in).
#
#   host/p18/reinstall-hooks.sh
. "$(dirname "$0")/common.sh"
[ $# -eq 0 ] || { say "usage: $0"; exit 64; }
py -m p18.cli reinstall-hooks
