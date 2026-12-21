#!/bin/sh
# Operator step: start the gateway session for P11. This is the only P11 process that holds the provider key.
#
#   scripts/start_gateway.sh                 dry run: says what would start
#   scripts/start_gateway.sh --pilot         cap $3 on the ledger's running total
#   scripts/start_gateway.sh --run           cap $35 on the ledger's running total
#   scripts/start_gateway.sh --followup      cap $27.04 on the running total: review round 1's $7 on top of $20.04
#
# Export ANTHROPIC_API_KEY in this shell only, never in the shell that runs `make p11-pilot` or `make p11-run`.
set -eu
here=$(cd "$(dirname "$0")" && pwd)
root=$(cd "$here/../../.." && pwd)
cd "$root"
dry=""
[ "${2:-}" = "--dry-run" ] && dry="--dry-run"
case "${1:-}" in
  --pilot) set -- --cap 3 $dry ;;
  --run) set -- --cap 35 $dry ;;
  --followup) set -- --cap 27.04 $dry ;;
  *) set -- --cap 35 --dry-run ;;
esac
PYTHONPATH=".:shared:prototypes/p10-token-economics/src:prototypes/p11-reader/src" exec uv run python -m p11.gateway_session "$@"
