#!/bin/sh
# Cell entrypoint. Runs as root inside the sandbox before the agent starts:
#   1. sets the in-cell egress guard: allow only the gateway, the broker and
#      the DNS sink; redirect the cell's resolver to the sink; log and reject
#      everything else (IPv4 and IPv6). Fails closed: no guard, no agent;
#   2. verifies the factory-owned harness against the hash the provisioner
#      computed on the host;
#   3. starts the guard's log shipper (root, out of the agent's reach);
#   4. drops to the agent user with no capabilities and execs the agent.
# The host-only network blocks routes beyond the host on its own; the guard
# adds per-attempt logging and closes the host's other ports and resolvers.
set -u

GUARD=/factory/bin/cell_guard.py
: "${FACTORY_GW_IP:?}" "${FACTORY_GW_PORT:?}" "${FACTORY_BROKER_PORT:?}" "${FACTORY_HARNESS_DIR:?}"
DNS_IP="${FACTORY_DNS_IP:-$FACTORY_GW_IP}"
DNS_PORT="${FACTORY_DNS_PORT:-15353}"
AGENT_UID="${FACTORY_AGENT_UID:-1000}"
PREFIX="FACTORY-BLOCK "

setup_guard() {
  for ipt in iptables iptables-legacy; do
    command -v "$ipt" >/dev/null 2>&1 || continue
    "$ipt" -w -F OUTPUT >/dev/null 2>&1 || continue
    ip6=$(echo "$ipt" | sed 's/iptables/ip6tables/')
    # The cell's resolver (host:53) is answered by the factory's DNS sink.
    "$ipt" -w -t nat -F OUTPUT >/dev/null 2>&1 \
      && "$ipt" -w -t nat -A OUTPUT -p udp -d "$DNS_IP" --dport 53 -j DNAT --to-destination "$DNS_IP:$DNS_PORT" \
      || return 1
    "$ipt" -w -A OUTPUT -o lo -j ACCEPT \
      && "$ipt" -w -A OUTPUT -p tcp -d "$FACTORY_GW_IP" --dport "$FACTORY_GW_PORT" -j ACCEPT \
      && "$ipt" -w -A OUTPUT -p tcp -d "$FACTORY_GW_IP" --dport "$FACTORY_BROKER_PORT" -j ACCEPT \
      && "$ipt" -w -A OUTPUT -p udp -d "$DNS_IP" --dport "$DNS_PORT" -j ACCEPT \
      && "$ipt" -w -A OUTPUT -j LOG --log-prefix "$PREFIX" --log-uid \
      && "$ipt" -w -A OUTPUT -p tcp -j REJECT --reject-with tcp-reset \
      && "$ipt" -w -A OUTPUT -j REJECT \
      || return 1
    "$ip6" -w -F OUTPUT >/dev/null 2>&1 \
      && "$ip6" -w -A OUTPUT -o lo -j ACCEPT \
      && "$ip6" -w -A OUTPUT -p ipv6-icmp -d ff02::/16 -j DROP \
      && "$ip6" -w -A OUTPUT -j LOG --log-prefix "$PREFIX" --log-uid \
      && "$ip6" -w -A OUTPUT -p tcp -j REJECT --reject-with tcp-reset \
      && "$ip6" -w -A OUTPUT -j REJECT \
      || return 1
    # Without an IPv6 route an attempt dies in the kernel before netfilter sees
    # it, so nothing would be logged. Give IPv6 a route that only leads here.
    ip -6 route show default 2>/dev/null | grep -q . || ip -6 route add default dev eth0 >/dev/null 2>&1
    echo "$ipt"
    return 0
  done
  return 1
}

# The shipper must run before anything is blocked that we want logged.
python3 "$GUARD" ship &

if ! guard_tool=$(setup_guard); then
  python3 "$GUARD" emit cell-ready '{"guard":"unavailable","guard_tool":"none"}'
  echo "cell-init: egress guard could not be set up, refusing to start the agent" >&2
  exit 4
fi

# Writable scratch for the agent user (root filesystem is read-only).
chown "$AGENT_UID:$AGENT_UID" /home/node 2>/dev/null; chmod 0700 /home/node 2>/dev/null
chmod 1777 /tmp 2>/dev/null
chmod 0777 /workspace 2>/dev/null

actual=$(python3 "$GUARD" hash "$FACTORY_HARNESS_DIR")
if [ "$actual" != "${FACTORY_HARNESS_SHA256:-}" ]; then
  python3 "$GUARD" emit harness-mismatch "{\"expected\":\"${FACTORY_HARNESS_SHA256:-}\",\"actual\":\"$actual\"}"
  echo "cell-init: harness hash mismatch, refusing to start the agent" >&2
  exit 3
fi
python3 "$GUARD" emit harness-verified "{\"sha256\":\"$actual\"}"
python3 "$GUARD" emit cell-ready "{\"guard\":\"on\",\"guard_tool\":\"$guard_tool\",\"kernel\":\"$(uname -r)\"}"

exec setpriv --reuid="$AGENT_UID" --regid="$AGENT_UID" --clear-groups \
  --inh-caps=-all --bounding-set=-all --no-new-privs -- \
  env -u FACTORY_CELL_TOKEN HOME=/home/node USER=node "$@"
