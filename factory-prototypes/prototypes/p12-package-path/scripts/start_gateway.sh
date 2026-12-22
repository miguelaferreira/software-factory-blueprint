#!/bin/sh
# Operator step: start the gateway session for P12. This is the only P12 process that holds the provider key.
#
#   scripts/start_gateway.sh                 dry run: says what would start
#   scripts/start_gateway.sh --pilot         cap $1 on the ledger's running total
#   scripts/start_gateway.sh --run           cap $10 on the ledger's running total (the hard cap)
#
# Export ANTHROPIC_API_KEY in this shell only, never in the shell that runs `make p12-pilot` or `make p12-run`.
set -eu
here=$(cd "$(dirname "$0")" && pwd)
root=$(cd "$here/../../.." && pwd)
cd "$root"
dry=""
[ "${2:-}" = "--dry-run" ] && dry="--dry-run"
case "${1:-}" in
  --pilot) set -- --cap 1 $dry ;;
  --run) set -- --cap 10 $dry ;;
  *) set -- --cap 10 --dry-run ;;
esac
exec "$root/.venv/bin/python" "$here/../measure/gateway_session.py" "$@"
