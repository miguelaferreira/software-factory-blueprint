#!/bin/sh
# Operator step: is the host firewall for cells installed and loaded? It only asks for the status and changes nothing.
#
#   scripts/check_firewall.sh --dry-run      says what it would run
#   scripts/check_firewall.sh                runs it (put sudo in front for more detail)
set -eu
root=$(cd "$(dirname "$0")/../../.." && pwd)
if [ "${1:-}" = "--dry-run" ]; then
  echo "would run: $root/host/cell-firewall.sh status"
  exit 0
fi
exec "$root/host/cell-firewall.sh" status
