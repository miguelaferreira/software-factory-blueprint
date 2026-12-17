#!/usr/bin/env python3
"""In-cell guard helper (runs as root inside the sandbox; stdlib only).

  hash <dir>             print the harness tree hash (same algorithm as the host)
  emit <kind> <json>     send one event to the broker
  ship                   bind the guard's NFLOG group and forward every egress-guard
                         rejection to the broker as an egress-blocked event
                         (writes READY_FILE once bound, so cell-init can fail closed)
"""

import hashlib
import ipaddress
import json
import os
import socket
import struct
import sys
import time
import urllib.request
from pathlib import Path

LOG_PREFIX = "FACTORY-BLOCK "
READY_FILE = "/run/factory-guard-shipping"
TOKEN_HEADER = "X-Factory-Cell-Token"
EVENTS_PATH = "/v1/cell-events"


def hash_tree(root: str) -> str:
    digest = hashlib.sha256()
    base = Path(root)
    for path in sorted(p for p in base.rglob("*") if p.is_file()):
        digest.update(path.relative_to(base).as_posix().encode() + b"\0")
        digest.update(hashlib.sha256(path.read_bytes()).digest())
    return digest.hexdigest()


def emit(kind: str, data: dict) -> None:
    url = f"http://{os.environ['FACTORY_GW_IP']}:{os.environ['FACTORY_BROKER_PORT']}{EVENTS_PATH}"
    body = json.dumps(dict(data, kind=kind, cell_time=time.time())).encode()
    request = urllib.request.Request(url, data=body, method="POST", headers={
        "Content-Type": "application/json", TOKEN_HEADER: os.environ.get("FACTORY_CELL_TOKEN", "")})
    for attempt in range(5):
        try:
            urllib.request.urlopen(request, timeout=5).read()
            return
        except OSError as exc:
            error = exc
            time.sleep(0.2 * (attempt + 1))
    print(f"guard: could not send {kind} to the broker: {error}", file=sys.stderr, flush=True)


# NFLOG: netfilter hands each logged packet to a netlink socket in the cell's
# own network namespace. Unlike the kernel log, this works where the cell
# shares a kernel with others and cannot read /dev/kmsg (rootless Podman).
NFLOG_GROUP = 7
NETLINK_NETFILTER = 12
NFNL_SUBSYS_ULOG = 4
NFULNL_MSG_PACKET = 0
NFULNL_MSG_CONFIG = 1
NFULA_CFG_CMD = 1
NFULA_CFG_MODE = 2
NFULA_CFG_TIMEOUT = 3
NFULA_CFG_QTHRESH = 4
NFULA_CFG_FLAGS = 6
NFULNL_CFG_CMD_BIND = 1
NFULNL_CFG_CMD_PF_BIND = 3
NFULNL_COPY_PACKET = 2
NFULNL_CFG_F_UID = 0x0008
NFULA_PAYLOAD = 9
NFULA_PREFIX = 10
NFULA_UID = 11
NLMSG_ERROR = 2
NLM_F_REQUEST = 1
NLM_F_ACK = 4
COPY_RANGE = 128
TEST_UID = os.environ.get("FACTORY_TEST_UID", "1001")
RUNNER_TEST = "test"  # tags a blocked packet the factory's test user sent (0021); the broker checks the token
PROTOCOLS = {6: "TCP", 17: "UDP", 1: "ICMP", 58: "ICMPv6"}


def _attr(kind: int, data: bytes) -> bytes:
    length = 4 + len(data)
    return struct.pack("HH", length, kind) + data + b"\0" * ((4 - length % 4) % 4)


def _config(seq: int, family: int, group: int, attrs: bytes) -> bytes:
    body = struct.pack("BBH", family, 0, socket.htons(group)) + attrs
    header = struct.pack("IHHII", 16 + len(body), (NFNL_SUBSYS_ULOG << 8) | NFULNL_MSG_CONFIG,
                         NLM_F_REQUEST | NLM_F_ACK, seq, 0)
    return header + body


def parse_packet(family: int, payload: bytes) -> dict:
    """Destination, port and protocol of the first bytes of an IP packet."""
    if family == socket.AF_INET and len(payload) >= 20:
        header_len, proto = (payload[0] & 0x0F) * 4, payload[9]
        src, dst = ipaddress.ip_address(payload[12:16]), ipaddress.ip_address(payload[16:20])
    elif family == socket.AF_INET6 and len(payload) >= 40:
        header_len, proto = 40, payload[6]
        src, dst = ipaddress.ip_address(payload[8:24]), ipaddress.ip_address(payload[24:40])
    else:
        return {"dst": "", "dport": None, "proto": "", "src": ""}
    dport = None
    if proto in (6, 17) and len(payload) >= header_len + 4:
        dport = struct.unpack(">H", payload[header_len + 2:header_len + 4])[0]
    return {"dst": str(dst), "dport": dport, "proto": PROTOCOLS.get(proto, str(proto)), "src": str(src)}


def parse_nflog(data: bytes) -> list[dict]:
    """Blocked-packet records from one netlink read (only those with our prefix)."""
    blocks, offset = [], 0
    while offset + 16 <= len(data):
        length, msg_type = struct.unpack("IH", data[offset:offset + 6])
        if length < 16:
            break
        if (msg_type >> 8) == NFNL_SUBSYS_ULOG and (msg_type & 0xFF) == NFULNL_MSG_PACKET:
            family = data[offset + 16]
            prefix, payload, uid = b"", b"", ""
            at = offset + 20
            while at + 4 <= offset + length:
                attr_len, attr_type = struct.unpack("HH", data[at:at + 4])
                if attr_len < 4:
                    break
                value = data[at + 4:at + attr_len]
                kind = attr_type & 0x7FFF
                if kind == NFULA_PREFIX:
                    prefix = value.rstrip(b"\0")
                elif kind == NFULA_PAYLOAD:
                    payload = value
                elif kind == NFULA_UID and len(value) >= 4:
                    uid = str(struct.unpack(">I", value[:4])[0])
                at += (attr_len + 3) & ~3
            if prefix.decode(errors="replace").strip() == LOG_PREFIX.strip():
                blocks.append(dict(parse_packet(family, payload), uid=uid))
        offset += (length + 3) & ~3
    return blocks


def nflog_socket(group: int = NFLOG_GROUP) -> socket.socket:
    """Bind the NFLOG group; raises OSError if the kernel refuses."""
    sock = socket.socket(socket.AF_NETLINK, socket.SOCK_RAW, NETLINK_NETFILTER)
    sock.bind((0, 0))
    steps = [(socket.AF_INET, 0, _attr(NFULA_CFG_CMD, struct.pack("B", NFULNL_CFG_CMD_PF_BIND))),
             (socket.AF_INET6, 0, _attr(NFULA_CFG_CMD, struct.pack("B", NFULNL_CFG_CMD_PF_BIND))),
             (0, group, _attr(NFULA_CFG_CMD, struct.pack("B", NFULNL_CFG_CMD_BIND))),
             (0, group, _attr(NFULA_CFG_MODE, struct.pack(">IBB", COPY_RANGE, NFULNL_COPY_PACKET, 0))),
             # Deliver every packet at once: the kernel otherwise batches up to
             # 100 packets or one second, and a cell that exits sooner loses them.
             (0, group, _attr(NFULA_CFG_QTHRESH, struct.pack(">I", 1))),
             (0, group, _attr(NFULA_CFG_TIMEOUT, struct.pack(">I", 0))),
             (0, group, _attr(NFULA_CFG_FLAGS, struct.pack(">H", NFULNL_CFG_F_UID)))]
    for seq, (family, grp, attrs) in enumerate(steps, 1):
        sock.send(_config(seq, family, grp, attrs))
        reply = sock.recv(4096)
        if struct.unpack("H", reply[4:6])[0] == NLMSG_ERROR:
            errno = -struct.unpack("i", reply[16:20])[0]
            # The UID flag is optional: older kernels refuse it, the rest is required.
            if errno and steps[seq - 1][2][2:4] != struct.pack("H", NFULA_CFG_FLAGS):
                raise OSError(errno, f"NFLOG config step {seq} refused")
    return sock


def ship() -> None:
    try:
        sock = nflog_socket()
    except OSError as exc:
        emit("egress-blocked", {"dst": "", "error": f"nflog unavailable: {exc}"})
        return
    Path(READY_FILE).write_text(str(NFLOG_GROUP))
    while True:
        try:
            data = sock.recv(65536)
        except OSError:  # ENOBUFS when the queue overflowed; keep going
            continue
        for block in parse_nflog(data):
            print(f"guard: blocked {block['proto']} {block['dst']}:{block['dport']}", file=sys.stderr, flush=True)
            # The kernel names the socket's owner, so the tag is the guard's, not the sender's.
            emit("egress-blocked", dict(block, runner=RUNNER_TEST) if block["uid"] == TEST_UID else block)


def main(argv: list[str]) -> int:
    if argv[1] == "hash":
        print(hash_tree(argv[2]))
    elif argv[1] == "emit":
        emit(argv[2], json.loads(argv[3]) if len(argv) > 3 else {})
    elif argv[1] == "ship":
        ship()
    else:
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
