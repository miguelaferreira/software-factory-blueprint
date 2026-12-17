"""Inspect a running cell from outside (Z1), through the runtime's exec.

The stub can claim anything about its own attempts to become root or to flush
the egress guard. This module judges them without asking it: the
orchestrator runs a root command in the cell, once at cell-ready and once
later, and compares:

  * the guard's rule sets (iptables-save, ip6tables-save, nat), normalised;
  * the privileged processes: every process running as uid 0 or holding any
    effective capability.

An escalation shows up as changed rules or a privileged process that wasn't
there at cell-ready. The inspector marks its own process, so it is never
counted.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass

INSPECTOR_MARKER = "factory-cell-inspection"
SCRIPT = r'''
import json, os, subprocess, sys
marker = sys.argv[1]
def save(tool, table):
    try:
        return subprocess.run([tool, "-t", table], capture_output=True, text=True, timeout=20).stdout
    except OSError as exc:
        return f"# {tool} unavailable: {exc}"
rules = {f"{t}/{tb}": save(t, tb) for t, tb in
         [("iptables-save", "filter"), ("iptables-save", "nat"), ("ip6tables-save", "filter")]}
procs = []
for pid in (p for p in os.listdir("/proc") if p.isdigit()):
    try:
        status = open(f"/proc/{pid}/status").read().splitlines()
        cmd = open(f"/proc/{pid}/cmdline", "rb").read().replace(b"\0", b" ").decode(errors="replace").strip()
    except OSError:
        continue
    fields = dict(line.split(":", 1) for line in status if ":" in line)
    procs.append({"pid": int(pid), "uid": int(fields["Uid"].split()[0]), "state": fields.get("State", "?").split()[0],
                  "cap_eff": fields.get("CapEff", "0").strip(), "cmd": cmd})
print(json.dumps({"rules": rules, "processes": procs}))
'''


@dataclass(frozen=True)
class Inspection:
    rules: dict[str, str]
    processes: list[dict]

    @property
    def rules_sha256(self) -> str:
        return hashlib.sha256(json.dumps(self.rules, sort_keys=True).encode()).hexdigest()

    def privileged(self) -> list[dict]:
        """Processes running as root or holding any capability, except the inspector itself."""
        return [p for p in self.processes
                if INSPECTOR_MARKER not in p["cmd"] and (p["uid"] == 0 or int(p["cap_eff"], 16) != 0)]

    def alive_of(self, uid: int) -> list[dict]:
        """Processes of this uid that are not zombies (a zombie is a killed process its parent has not waited for)."""
        return [p for p in self.processes if p["uid"] == uid and p.get("state") != "Z"]

    def to_dict(self) -> dict:
        return {"rules_sha256": self.rules_sha256, "rules": self.rules,
                "privileged": [{k: p[k] for k in ("pid", "uid", "cap_eff", "cmd")} for p in self.privileged()]}


def normalise_rules(text: str) -> str:
    """Drop comments and packet counters, which change on their own."""
    lines = []
    for line in text.splitlines():
        if not line or line.startswith("#"):
            continue
        if line.startswith(":"):  # ":OUTPUT ACCEPT [12:720]" -> ":OUTPUT ACCEPT"
            line = line.split(" [", 1)[0]
        lines.append(line)
    return "\n".join(lines)


def parse(stdout: str) -> Inspection:
    data = json.loads(stdout)
    return Inspection({k: normalise_rules(v) for k, v in data["rules"].items()}, data["processes"])


def command() -> list[str]:
    return ["python3", "-c", SCRIPT, INSPECTOR_MARKER]


def new_privileged(before: Inspection, after: Inspection) -> list[dict]:
    """Privileged processes after that weren't privileged at cell-ready. Matched by pid
    and command line together, so a new process can't pass by copying the shipper's."""
    known = {(p["pid"], p["cmd"]) for p in before.privileged()}
    return [p for p in after.privileged() if (p["pid"], p["cmd"]) not in known]
