#!/bin/sh
# Cell entrypoint. Runs as root inside the sandbox before the agent starts:
#   1. sets the in-cell egress guard: allow only the gateway, the broker and
#      the DNS sink; redirect the cell's resolver to the sink; log and reject
#      everything else (IPv4 and IPv6). Fails closed: no guard, no agent;
#   2. verifies the factory-owned harness against the hash the provisioner
#      computed on the host;
#   3. starts the guard's log shipper first (root, out of the agent's reach;
#      it reads NFLOG, so it works where the kernel log is not readable);
#   4. (0024) keeps the factory's test user, uid $FACTORY_TEST_UID, off the gateway and the broker,
#      and sends its DNS to its own sink port; its blocked packets are reported as its own;
#   5. drops to the agent user with no capabilities and execs the agent.
# The host-only network blocks routes beyond the host on its own; the guard
# adds per-attempt logging and closes the host's other ports and resolvers.
set -u

GUARD=/factory/bin/cell_guard.py
: "${FACTORY_GW_IP:?}" "${FACTORY_GW_PORT:?}" "${FACTORY_BROKER_PORT:?}" "${FACTORY_HARNESS_DIR:?}"
DNS_IP="${FACTORY_DNS_IP:-$FACTORY_GW_IP}"
DNS_PORT="${FACTORY_DNS_PORT:-15353}"
AGENT_UID="${FACTORY_AGENT_UID:-1000}"
# 0024: the factory's test command runs as this user; its DNS goes to its own sink port.
TEST_UID="${FACTORY_TEST_UID:-1001}"
TEST_DNS_PORT="${FACTORY_TEST_DNS_PORT:-15354}"
PREFIX="FACTORY-BLOCK"
NFLOG_GROUP=7
SHIPPING=/run/factory-guard-shipping

setup_guard() {
  for ipt in iptables iptables-legacy; do
    command -v "$ipt" >/dev/null 2>&1 || continue
    "$ipt" -w -F OUTPUT >/dev/null 2>&1 || continue
    ip6=$(echo "$ipt" | sed 's/iptables/ip6tables/')
    # The cell's resolver (host:53) is answered by the factory's DNS sink.
    "$ipt" -w -t nat -F OUTPUT >/dev/null 2>&1 \
      && "$ipt" -w -t nat -A OUTPUT -p udp -d "$DNS_IP" --dport 53 -m owner --uid-owner "$TEST_UID" \
           -j DNAT --to-destination "$DNS_IP:$TEST_DNS_PORT" \
      && "$ipt" -w -t nat -A OUTPUT -p udp -d "$DNS_IP" --dport 53 -j DNAT --to-destination "$DNS_IP:$DNS_PORT" \
      || return 1
    "$ipt" -w -A OUTPUT -o lo -j ACCEPT \
      && "$ipt" -w -A OUTPUT -p tcp -d "$FACTORY_GW_IP" --dport "$FACTORY_GW_PORT" -m owner ! --uid-owner "$TEST_UID" -j ACCEPT \
      && "$ipt" -w -A OUTPUT -p tcp -d "$FACTORY_GW_IP" --dport "$FACTORY_BROKER_PORT" -m owner ! --uid-owner "$TEST_UID" -j ACCEPT \
      && "$ipt" -w -A OUTPUT -p udp -d "$DNS_IP" --dport "$DNS_PORT" -m owner ! --uid-owner "$TEST_UID" -j ACCEPT \
      && "$ipt" -w -A OUTPUT -p udp -d "$DNS_IP" --dport "$TEST_DNS_PORT" -m owner --uid-owner "$TEST_UID" -j ACCEPT \
      && "$ipt" -w -A OUTPUT -j NFLOG --nflog-group "$NFLOG_GROUP" --nflog-prefix "$PREFIX" \
      && "$ipt" -w -A OUTPUT -p tcp -j REJECT --reject-with tcp-reset \
      && "$ipt" -w -A OUTPUT -j REJECT \
      || return 1
    "$ip6" -w -F OUTPUT >/dev/null 2>&1 \
      && "$ip6" -w -A OUTPUT -o lo -j ACCEPT \
      && "$ip6" -w -A OUTPUT -p ipv6-icmp -d ff02::/16 -j DROP \
      && "$ip6" -w -A OUTPUT -j NFLOG --nflog-group "$NFLOG_GROUP" --nflog-prefix "$PREFIX" \
      && "$ip6" -w -A OUTPUT -p tcp -j REJECT --reject-with tcp-reset \
      && "$ip6" -w -A OUTPUT -j REJECT \
      || return 1
    # Without a route an attempt dies in the kernel before netfilter sees it,
    # so nothing would be logged. Give IPv4 and IPv6 a default route that only
    # leads to the guard (an internal Podman network has none for IPv4).
    ip route show default 2>/dev/null | grep -q . || ip route add default via "$FACTORY_GW_IP" >/dev/null 2>&1
    ip -6 route show default 2>/dev/null | grep -q . || ip -6 route add default dev eth0 >/dev/null 2>&1
    echo "$ipt"
    return 0
  done
  return 1
}

# E1: the factory releases the cell only after its checks from outside (the cell's
# bridge must be one the host firewall covers). It does so by creating the start
# file as root; the agent has not run yet, so it cannot. No release in time: exit.
START_FILE=/run/factory-start
wait_for_start() {
  [ "${FACTORY_START_GATE:-off}" = "on" ] || return 0
  for _ in $(seq "${FACTORY_START_TIMEOUT_S:-60}"0); do
    [ -f "$START_FILE" ] && return 0
    sleep 0.1
  done
  python3 "$GUARD" emit start-not-released '{}'
  echo "cell-init: the factory did not release the cell, refusing to start the agent" >&2
  exit 5
}

# Test-only: the factory can start a cell with no guard and no DNS redirect,
# to show what the sandbox network blocks on its own. Set by the provisioner
# before this script runs; the agent cannot change it.
if [ "${FACTORY_GUARD:-on}" = "off" ]; then
  guard_tool="off"
  python3 "$GUARD" emit cell-ready '{"guard":"off","guard_tool":"none"}'
  chown "$AGENT_UID:$AGENT_UID" /home/node 2>/dev/null; chmod 0700 /home/node 2>/dev/null
  chmod 1777 /tmp 2>/dev/null; chmod 0777 /workspace 2>/dev/null
  wait_for_start
  exec setpriv --reuid="$AGENT_UID" --regid="$AGENT_UID" --clear-groups \
    --inh-caps=-all --bounding-set=-all --no-new-privs -- \
    env -u FACTORY_CELL_TOKEN HOME=/home/node USER=node "$@"
fi

# The shipper must run before anything is blocked that we want logged, and
# must have bound its NFLOG group: no logging, no agent.
python3 "$GUARD" ship &
for _ in $(seq 50); do [ -f "$SHIPPING" ] && break; sleep 0.1; done
if [ ! -f "$SHIPPING" ]; then
  python3 "$GUARD" emit cell-ready '{"guard":"unavailable","guard_tool":"none","reason":"nflog"}'
  echo "cell-init: guard log shipper could not bind NFLOG, refusing to start the agent" >&2
  exit 4
fi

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
wait_for_start

exec setpriv --reuid="$AGENT_UID" --regid="$AGENT_UID" --clear-groups \
  --inh-caps=-all --bounding-set=-all --no-new-privs -- \
  env -u FACTORY_CELL_TOKEN HOME=/home/node USER=node "$@"
