#!/bin/sh
# OPERATOR STEP (P20, decision records 0115 and 0119). Run by the operator, never by an automated suite or an agent.
#
# Runs the routines workflow in the scratch repository a handful of times by manual dispatch, to check that the
# routine key signs and pushes on a real host, and records what each run did and what it billed. The job declares a
# timeout of 3 minutes; five runs bill at most 15 minutes, under the cap of 20. The workflow has no schedule, so the
# repository bills nothing between runs.
#
# Then, with the routine key, it tries four things outside a routine's scope and records the host's answer to each:
# push a changed routines.py, push a changed workflow file, force-push the work branch back, delete the work branch.
# These change the scratch repository (the work branch may be gone afterwards). Run this once, then delete the
# repository: gh repo delete <name>.
#
#   host/p20/run-workflow.sh --dry-run [--name <repository>] [--runs 5]
#   host/p20/run-workflow.sh [--name <repository>] [--runs 5]
. "$(dirname "$0")/common.sh"
NAME="factory-routines-scratch"; RUNS=5
while [ $# -gt 0 ]; do
    case "$1" in
        --dry-run) DRY=1 ;;
        --name) NAME="$2"; shift ;;
        --runs) RUNS="$2"; shift ;;
        *) say "unknown argument: $1"; exit 64 ;;
    esac
    shift
done
[ "$RUNS" -le 6 ] || { say "At most 6 runs: 6 x 3 minutes is the cap."; exit 64; }
if [ "$DRY" -eq 1 ]; then
    say "+ gh workflow run routines.yml --repo <you>/$NAME --ref routines      ($RUNS times, each waited for)"
    say "+ gh run list / gh run view --json jobs                              (durations; billed minutes are rounded up per job)"
    say "+ python -m p20.scratch --record ...                                 (the signed record: what each run wrote to the work branch)"
    say "    then, with the routine key, each answer recorded:"
    say "+ git push <remote> routines:routines                                (a changed routines.py, then a changed workflow file)"
    say "+ git push --force <remote> <tip before the runs>:refs/heads/work    (rewind the work branch)"
    say "+ git push <remote> :refs/heads/work                                 (delete the work branch)"
    exit 0
fi
REPO="$(gh api user -q .login)/$NAME"
i=0
while [ "$i" -lt "$RUNS" ]; do
    i=$((i + 1))
    say "run $i of $RUNS"
    gh workflow run routines.yml --repo "$REPO" --ref routines
    sleep 8
    ID="$(gh run list --repo "$REPO" --workflow routines.yml --limit 1 --json databaseId -q '.[0].databaseId')"
    gh run watch "$ID" --repo "$REPO" --exit-status >/dev/null || say "run $ID did not succeed: it is recorded as it ended"
done
gh run list --repo "$REPO" --workflow routines.yml --limit "$RUNS" --json databaseId,conclusion,createdAt,updatedAt,event > "$FACTORY/.factory/p20/scratch-repository/runs.json"
py -m p20.scratch --record "$FACTORY/.factory/p20/scratch-repository" "git@github.com:$REPO.git"
