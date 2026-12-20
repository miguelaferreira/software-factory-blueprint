# Shared by the P20 operator scripts. Sourced, not run.
set -eu
HERE="$(cd "$(dirname "$0")" && pwd)"
FACTORY="$(cd "$HERE/../.." && pwd)"
P20_PATH="$FACTORY:$FACTORY/shared:$FACTORY/shared/stub_agent:$FACTORY/prototypes/p14-gate-core/src:$FACTORY/prototypes/p15-test-integrity/src:$FACTORY/prototypes/p18-confirmation-flow/src:$FACTORY/prototypes/p20-scheduler/src"
KEY_DIR="${FACTORY_CONFIRMATION_KEYS:-$HOME/.ssh/factory-confirmation}"
DRY=0
say() { printf '%s\n' "$*"; }
run() {  # print a command; run it unless this is a dry run
    say "+ $*"
    if [ "$DRY" -eq 0 ]; then "$@"; fi
}
py() { (cd "$FACTORY" && PYTHONPATH="$P20_PATH" uv run python "$@"); }
