#!/bin/sh
# OPERATOR STEP (P20, decision record 0115). Run by the operator, never by an automated suite or an agent.
#
# Creates what the remote routines need on a real git host, and nothing more:
#   * a scratch PRIVATE repository under your account (default name: factory-routines-scratch);
#   * a routine key pair made here; its public half becomes a deploy key with write access, its private half the
#     repository secret FACTORY_ROUTINE_KEY. A credential in a host's secret store is a Red Zone: you create it;
#   * a branch `routines` holding the workflow, routines.py and policy.json, and a branch `work` holding a small
#     work state for the routines to read (one expired claim, one waiting request, one old self-test record).
# The scratch repository has no pre-receive hook: on this host the routine key's scope is enforced by readers only.
# The workflow runs by manual dispatch only (0119): creating the repository starts no run and bills nothing.
#
#   host/p20/create-scratch-repository.sh --dry-run            show every command, create nothing
#   host/p20/create-scratch-repository.sh [--name <repository>]
#
# Needs the git host's CLI (`gh`), logged in as you. To remove everything afterwards: gh repo delete <name>.
. "$(dirname "$0")/common.sh"
NAME="factory-routines-scratch"
while [ $# -gt 0 ]; do
    case "$1" in
        --dry-run) DRY=1 ;;
        --name) NAME="$2"; shift ;;
        *) say "unknown argument: $1"; exit 64 ;;
    esac
    shift
done
command -v gh >/dev/null || { say "The git host's CLI (gh) is not installed. STOP."; exit 2; }
SCRATCH="$FACTORY/.factory/p20/scratch-repository"
KEY="$SCRATCH/routine-key/routine"
say "1. The scratch private repository."
run gh repo create "$NAME" --private --description "Scratch repository for the software factory's routine workflow (P20). Safe to delete."
say "2. The routine key: made here, never committed."
run mkdir -p "$SCRATCH/routine-key"
[ -f "$KEY" ] || run ssh-keygen -q -t ed25519 -N "" -C "routine@factory" -f "$KEY"
run gh repo deploy-key add "$KEY.pub" --repo "$(gh api user -q .login 2>/dev/null || echo you)/$NAME" --title "factory routine key (P20)" --allow-write
say "3. The secret the workflow reads."
if [ "$DRY" -eq 0 ]; then
    gh secret set FACTORY_ROUTINE_KEY --repo "$(gh api user -q .login)/$NAME" < "$KEY"
    say "+ gh secret set FACTORY_ROUTINE_KEY < $KEY"
else
    say "+ gh secret set FACTORY_ROUTINE_KEY --repo <you>/$NAME < $KEY"
fi
say "4. The branches: routines (workflow, routines.py, policy.json) and work (a small work state)."
if [ "$DRY" -eq 0 ]; then
    py -m p20.scratch "$SCRATCH" "git@github.com:$(gh api user -q .login)/$NAME.git" "$KEY"
else
    say "+ python -m p20.scratch $SCRATCH git@github.com:<you>/$NAME.git $KEY"
fi
say "Done. Next: host/p20/run-workflow.sh --name $NAME"
