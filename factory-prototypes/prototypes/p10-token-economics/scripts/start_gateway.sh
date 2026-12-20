#!/bin/sh
# Operator step: start the gateway session for P10. This is the only P10 process that holds the provider key.
#
#   scripts/start_gateway.sh                 dry run: says what would start
#   scripts/start_gateway.sh --pilot         cap $3 on the ledger's running total
#   scripts/start_gateway.sh --run           cap $35 on the ledger's running total
#   scripts/start_gateway.sh --review1       cap $31.11: review round 1's $5 on top of the $26.11 already spent
#   scripts/start_gateway.sh --review2       cap $29.59: review round 2's $1 on top of the $28.59 already spent
#
# Export ANTHROPIC_API_KEY in this shell only, never in the shell that runs `make p10` or `make p10-run`.
set -eu
here=$(cd "$(dirname "$0")" && pwd)
root=$(cd "$here/../../.." && pwd)
cd "$root"
dry=""
[ "${2:-}" = "--dry-run" ] && dry="--dry-run"
case "${1:-}" in
  --pilot) set -- --cap 3 $dry ;;
  --run) set -- --cap 35 $dry ;;
  --review1) set -- --cap 31.11 $dry ;;
  --review2) set -- --cap 29.59 $dry ;;
  *) set -- --cap 35 --dry-run ;;
esac
PYTHONPATH=".:shared:prototypes/p10-token-economics/src" exec uv run python -m p10.gateway_session "$@"
