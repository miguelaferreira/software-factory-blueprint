"""Podman (rootless, podman machine on macOS) as the sandbox runtime.

See docs/decisions/0010. Differences from Apple container that matter for
containment:
  * every container shares ONE Linux VM (the podman machine), so cells share
    a kernel: weaker isolation than one VM per cell;
  * an `--internal` network ends at that VM and cannot reach the operator
    host, so each run gets a factory-owned relay container on the internal
    network and on Podman's default network. The relay forwards only the
    gateway, broker and DNS-sink ports to the host (host.containers.internal);
    the host services see that traffic from loopback;
  * the cell cannot read the kernel log, so the guard logs through NFLOG
    (docs/decisions/0011).

The CLI talks to the machine over its local API socket, not SSH. Set
CONTAINER_HOST to override, or FACTORY_PODMAN_MACHINE to pick a machine
other than the default.
"""

from __future__ import annotations

import json
import os
import subprocess
import time
from pathlib import Path

from adapters.sandbox.bounded import run_bounded
from adapters.sandbox.interface import (
    SOURCE_DATE_EPOCH,
    LABEL_KEY,
    STATE_ABSENT,
    STATE_RUNNING,
    STATE_STOPPED,
    DEFAULT_MAX_OUTPUT,
    NETWORK_EGRESS,
    NETWORK_NONE,
    CellSpec,
    ExecResult,
    HostPorts,
    NetworkInfo,
    RuntimeInfo,
)

CLI = "podman"
MACHINE_ENV = "FACTORY_PODMAN_MACHINE"
TMPFS_EMPTY = "notmpcopyup"
HOST_ENV = "CONTAINER_HOST"
# Capabilities cell-init needs as root before it drops every capability for
# the agent: iptables and NFLOG, chown of scratch dirs, setpriv.
NAMESPACE_CAPABILITY = "SYS_ADMIN"
NAMESPACE_LABEL = "label=type:container_engine_t"
INIT_CAPABILITIES = ["NET_ADMIN", "CHOWN", "FOWNER", "DAC_OVERRIDE", "SETUID", "SETGID", "SETPCAP", "KILL"]
DEFAULT_NETWORK = "podman"
HOST_ALIAS = "host.containers.internal"
RELAY_SUFFIX = "-relay"
RESIDENT_PROGRAMS = ("krunkit", "vfkit", "gvproxy")  # the machine's VMM (by provider) and its user-mode network proxy
RELAY_ROLE_LABEL = "factory.role"
RELAY_ROLE = "relay"
RELAY_SCRIPT = "/factory/bin/relay.py"
RELAY_READY = "RELAY_READY"
RELAY_READY_TIMEOUT_S = 15.0
RELAY_UID = "1000:1000"
LOOPBACK_PEER = "127.0.0.1/32"
POLL_S = 0.1


class PodmanError(RuntimeError):
    pass


def _machine_args() -> list[str]:
    """The machine to use: FACTORY_PODMAN_MACHINE, else the one podman marks as default."""
    name = os.environ.get(MACHINE_ENV)
    if not name:
        proc = subprocess.run([CLI, "machine", "list", "--format", "json"], capture_output=True, text=True, timeout=60)
        machines = json.loads(proc.stdout or "[]") if proc.returncode == 0 else []
        default = [m["Name"].rstrip("*") for m in machines if m.get("Default")]
        name = default[0] if default else ""
    return [name] if name else []


def _environment() -> dict[str, str]:
    env = dict(os.environ)
    if HOST_ENV not in env:
        # The CLI's default SSH connection fails on some ~/.ssh/known_hosts
        # entries; the machine's API socket needs no SSH at all.
        proc = subprocess.run([CLI, "machine", "inspect", *_machine_args(), "--format",
                               "{{.ConnectionInfo.PodmanSocket.Path}}"], capture_output=True, text=True, timeout=60)
        if proc.returncode != 0 or not proc.stdout.strip():
            raise PodmanError(f"no podman machine socket: {proc.stderr.strip()}")
        env[HOST_ENV] = "unix://" + proc.stdout.strip()
    return env


class PodmanRuntime:
    name = "podman"

    def __init__(self) -> None:
        self._env: dict[str, str] | None = None

    def _cli(self, *args: str, check: bool = True, timeout: float = 600) -> subprocess.CompletedProcess:
        if self._env is None:
            self._env = _environment()
        proc = subprocess.run([CLI, *args], capture_output=True, text=True, timeout=timeout, env=self._env)
        if check and proc.returncode != 0:
            raise PodmanError(f"{CLI} {' '.join(args)} failed ({proc.returncode}): {proc.stderr.strip()}")
        return proc

    def info(self) -> RuntimeInfo:
        version = json.loads(self._cli("version", "--format", "json").stdout)
        host = json.loads(self._cli("info", "--format", "json").stdout)["host"]
        machine = json.loads(subprocess.run([CLI, "machine", "inspect", *_machine_args()], capture_output=True,
                                            text=True, timeout=60).stdout or "[{}]")[0]
        resources = machine.get("Resources", {})
        listed = json.loads(subprocess.run([CLI, "machine", "list", "--format", "json"], capture_output=True,
                                           text=True, timeout=60).stdout or "[]")
        vm_type = next((m.get("VMType") for m in listed if m["Name"].rstrip("*") == machine.get("Name")), None)
        rss = self._vm_host_rss_by_process_mib(machine.get("Name", ""))
        details = {
            "client_version": version.get("Client", {}).get("Version", "unknown"),
            "server_version": version.get("Server", {}).get("Version", "unknown"),
            "rootless": host.get("security", {}).get("rootless"),
            "network_backend": host.get("networkBackend"),
            "kernel": host.get("kernel"),
            "machine": {
                "name": machine.get("Name"),
                "vm_type": vm_type,
                "cpus": resources.get("CPUs"),
                "memory_mib": resources.get("Memory"),
                "disk_gib": resources.get("DiskSize"),
                "rootful": machine.get("Rootful"),
                "host_rss_by_process_mib": rss,
                "host_rss_mib": round(sum(rss.values()), 1) if rss else None,
            },
        }
        return RuntimeInfo(self.name, details["client_version"],
                           "containers in one shared Linux VM (rootless podman machine), shared guest kernel",
                           details)

    @staticmethod
    def _vm_host_rss_by_process_mib(machine_name: str) -> dict[str, float]:
        """`ps` resident memory, in MiB, of each process on the Mac that runs the machine: the VMM and the network proxy.

        One sample, taken when the record is written. It counts what is resident then: the guest memory the guest has
        touched, the VMM's own memory and the proxy's. It leaves out pages macOS has compressed or swapped out, so it moves
        with host memory pressure and is not bounded by the allocation (0042).
        """
        out = subprocess.run(["ps", "-axo", "rss=,command="], capture_output=True, text=True).stdout
        found: dict[str, float] = {}
        for line in out.splitlines():
            fields = line.split(None, 1)
            if len(fields) < 2 or not machine_name or machine_name not in fields[1]:
                continue
            program = Path(fields[1].split(None, 1)[0]).name
            if program in RESIDENT_PROGRAMS:
                found[program] = found.get(program, 0.0) + int(fields[0]) / 1024
        return {program: round(mib, 1) for program, mib in sorted(found.items())}

    def ensure_ready(self) -> None:
        self._cli("info")

    def build_image(self, context, containerfile, tag, build_args, no_cache=False):
        args = ["build", "-f", containerfile, "-t", tag]
        for key, value in build_args.items():
            args += ["--build-arg", f"{key}={value}"]
        if SOURCE_DATE_EPOCH in build_args:
            args += ["--source-date-epoch", build_args[SOURCE_DATE_EPOCH], "--rewrite-timestamp"]
        if no_cache:
            args.append("--no-cache")
        self._cli(*args, context, timeout=1800)

    def image_digest(self, ref: str) -> str:
        return json.loads(self._cli("image", "inspect", ref).stdout)[0]["Digest"]

    def image_exists(self, ref: str) -> bool:
        return self._cli("image", "exists", ref, check=False).returncode == 0

    def create_network(self, name: str, labels: dict[str, str], ports: HostPorts, image: str) -> NetworkInfo:
        args = ["network", "create", "--internal", "--disable-dns"]
        for key, value in labels.items():
            args += ["--label", f"{key}={value}"]
        self._cli(*args, name)
        subnet = json.loads(self._cli("network", "inspect", name).stdout)[0]["subnets"][0]["subnet"]
        relay_ip = self._start_relay(name, labels, ports, image)
        return NetworkInfo(name=name, subnet=subnet, host_ip=relay_ip, peer_subnet=LOOPBACK_PEER)

    def _start_relay(self, network: str, labels: dict[str, str], ports: HostPorts, image: str) -> str:
        relay = network + RELAY_SUFFIX
        args = ["run", "-d", "--pull", "never", "--name", relay, "--network", network, "--network", DEFAULT_NETWORK,
                "--cap-drop", "ALL", "--read-only", "--user", RELAY_UID, "--entrypoint", "python3",
                "-e", f"FACTORY_RELAY_TARGET={HOST_ALIAS}",
                "-e", "FACTORY_RELAY_TCP=" + ",".join(map(str, ports.tcp)),
                "-e", "FACTORY_RELAY_UDP=" + ",".join(map(str, ports.udp)),
                "--label", f"{RELAY_ROLE_LABEL}={RELAY_ROLE}"]
        for key, value in labels.items():
            args += ["--label", f"{key}={value}"]
        self._cli(*args, image, RELAY_SCRIPT)
        deadline = time.monotonic() + RELAY_READY_TIMEOUT_S
        while RELAY_READY not in self.logs(relay):
            if time.monotonic() > deadline or self.state(relay) != STATE_RUNNING:
                raise PodmanError(f"relay {relay} did not start: {self.logs(relay)[-500:]}")
            time.sleep(POLL_S)
        networks = json.loads(self._cli("inspect", relay).stdout)[0]["NetworkSettings"]["Networks"]
        return networks[network]["IPAddress"]

    def delete_network(self, name: str) -> None:
        self._cli("rm", "-f", "-v", "-t", "0", name + RELAY_SUFFIX, check=False)
        self._cli("network", "rm", "-f", name)

    def start_cell(self, spec: CellSpec) -> str:
        # container_engine_t (0052) may not run Podman's injected init; the gate runner is PID 1 there and waits for
        # everything it starts, and each test process has a PID namespace of its own.
        init = [] if spec.nested_namespaces else ["--init"]
        args = ["run", "-d", "--pull", "never", *init, "--name", spec.name, "--network", "podman" if spec.network == NETWORK_EGRESS else spec.network,
                "--cpus", str(spec.cpus), "--memory", spec.memory, "--cap-drop", "ALL"]
        for cap in spec.cap_add or INIT_CAPABILITIES:
            args += ["--cap-add", cap]
        if spec.nested_namespaces:  # 0052: container_t may not mount a new /proc; container_engine_t is confined and may
            args += ["--cap-add", NAMESPACE_CAPABILITY, "--security-opt", NAMESPACE_LABEL]
        if spec.network not in (NETWORK_NONE, NETWORK_EGRESS):  # a build cell (0044) keeps the runtime's resolver
            # Podman refuses both flags together with --network none (0042); a cell with no network has no resolver anyway.
            # No search domains: the VM's would turn every lookup into two (name and name.local). A build cell on a guarded
            # network (0144) has no resolver at all, and Podman refuses a search domain without one.
            args += ["--dns", spec.dns, "--dns-search", "."] if spec.dns else ["--dns", "none"]
        if spec.read_only_root:
            args.append("--read-only")
        for path in spec.tmpfs:
            # Empty, as on Apple container. Podman otherwise copies the image's
            # files at that path into the tmpfs (tmpcopyup), and a root-owned
            # leftover such as /tmp/opencode then blocks the agent user.
            args += ["--tmpfs", f"{path}:{TMPFS_EMPTY}"]
        for mount in spec.mounts:
            args += ["-v", f"{mount.source}:{mount.target}:{'ro' if mount.read_only else 'rw'}"]
        for key, value in spec.env.items():
            args += ["-e", f"{key}={value}"]
        for key, value in spec.labels.items():
            args += ["--label", f"{key}={value}"]
        self._cli(*args, spec.image, *spec.command)
        return spec.name

    def has_host_bridge(self) -> bool:
        return False

    def host_bridge(self, net: NetworkInfo) -> str:
        return ""  # cells reach the host through the per-run relay (0010), not a host bridge

    def state(self, cell: str) -> str:
        proc = self._cli("inspect", "--type", "container", cell, check=False)
        if proc.returncode != 0:
            return STATE_ABSENT
        return STATE_RUNNING if json.loads(proc.stdout)[0]["State"]["Running"] else STATE_STOPPED

    def cell_ip(self, cell: str) -> str | None:
        data = json.loads(self._cli("inspect", cell).stdout)[0]
        for network in data["NetworkSettings"]["Networks"].values():
            return network.get("IPAddress")
        return None

    def logs(self, cell: str) -> str:
        proc = self._cli("logs", cell, check=False)
        return proc.stdout + proc.stderr

    def exec(self, cell: str, argv: list[str], user: str = "0") -> str:
        return self._cli("exec", "--user", user, cell, *argv, timeout=60).stdout

    def run(self, cell: str, argv: list[str], user: str, timeout_s: float, max_output: int = DEFAULT_MAX_OUTPUT) -> ExecResult:
        if self._env is None:
            self._env = _environment()
        return run_bounded([CLI, "exec", "--user", user, cell, *argv], timeout_s=timeout_s, tail_bytes=max_output, env=self._env)

    def kill(self, cell: str) -> None:
        self._cli("kill", cell, check=False)

    def remove(self, cell: str) -> None:
        self._cli("rm", "-f", "-v", "-t", "0", cell, check=False)

    def memory_bytes(self, cell: str) -> int | None:
        proc = self._cli("stats", "--no-stream", "--no-reset", "--format", "{{.MemUsageBytes}}", cell, check=False)
        return _parse_bytes(proc.stdout.strip().split("/")[0]) if proc.returncode == 0 else None

    def list_cells(self, label_value: str) -> list[str]:
        out = self._cli("ps", "-a", "--filter", f"label={LABEL_KEY}={label_value}", "--format", "{{.Names}}").stdout
        return out.split()

    def list_networks(self, label_value: str) -> list[str]:
        out = self._cli("network", "ls", "--filter", f"label={LABEL_KEY}={label_value}",
                        "--format", "{{.Name}}").stdout
        return out.split()

    def host_processes(self, cell: str) -> list[str]:
        return []  # cells live inside the machine VM, not as processes on the Mac

    def other_leftovers(self, label_value: str) -> dict[str, list[str]]:
        label = f"label={LABEL_KEY}={label_value}"
        volumes = self._cli("volume", "ls", "--filter", label, "--format", "{{.Name}}").stdout.split()
        pods = self._cli("pod", "ps", "--filter", label, "--format", "{{.Name}}").stdout.split()
        return {"volumes": volumes, "pods": pods}


def _text(value) -> str:
    return value.decode(errors="replace") if isinstance(value, bytes) else (value or "")


UNITS = {"b": 1, "kb": 1000, "mb": 1000**2, "gb": 1000**3, "kib": 1024, "mib": 1024**2, "gib": 1024**3}


def _parse_bytes(text: str) -> int | None:
    """'45.3MB' or '45.3MiB' or '47472640' -> bytes."""
    text = text.strip().replace(" ", "").lower()
    number = text.rstrip("abcdefghijklmnopqrstuvwxyz")
    unit = text[len(number):] or "b"
    try:
        return int(float(number) * UNITS[unit])
    except (ValueError, KeyError):
        return None
