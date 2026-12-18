"""Apple `container` (native macOS containers) as the sandbox runtime.

Each container runs in its own lightweight Linux VM (Virtualization.framework),
so a cell has its own kernel. Cells attach only to a host-only network
(`--internal`): vmnet gives it no route beyond the host. See
docs/decisions/0001.
"""

from __future__ import annotations

import json
import subprocess
import time

from factory import host_firewall
from adapters.sandbox.bounded import run_bounded
from adapters.sandbox.interface import (
    SOURCE_DATE_EPOCH,
    LABEL_KEY,
    STATE_ABSENT,
    STATE_RUNNING,
    STATE_STOPPED,
    NETWORK_EGRESS,
    NETWORK_NONE,
    DEFAULT_MAX_OUTPUT,
    CellSpec,
    ExecResult,
    HostPorts,
    NetworkInfo,
    RuntimeInfo,
)

CLI = "container"
# Capabilities cell-init needs as root before it drops every capability for
# the agent: iptables and NFLOG, chown of scratch dirs, setpriv.
BRIDGE_WAIT_S = 5.0
NAMESPACE_CAPABILITY = "CAP_SYS_ADMIN"  # 0052: unshare and mount, for the runner of a test job
INIT_CAPABILITIES = ["CAP_NET_ADMIN", "CAP_CHOWN", "CAP_FOWNER", "CAP_DAC_OVERRIDE",
                     "CAP_SETUID", "CAP_SETGID", "CAP_SETPCAP", "CAP_KILL"]


class AppleContainerError(RuntimeError):
    pass


def _text(value) -> str:
    return value.decode(errors="replace") if isinstance(value, bytes) else (value or "")


def _cli(*args: str, check: bool = True, timeout: float = 600) -> subprocess.CompletedProcess:
    proc = subprocess.run([CLI, *args], capture_output=True, text=True, timeout=timeout)
    if check and proc.returncode != 0:
        raise AppleContainerError(f"{CLI} {' '.join(args)} failed ({proc.returncode}): {proc.stderr.strip()}")
    return proc


class AppleContainerRuntime:
    name = "apple-container"

    def info(self) -> RuntimeInfo:
        version = _cli("--version").stdout.strip()
        kernel = {}
        properties = _cli("system", "property", "ls", check=False).stdout
        for line in properties.splitlines():
            if line.startswith(("binaryPath", "digest", "url")) and "kata" in properties:
                key, _, value = line.partition("=")
                kernel[key.strip()] = value.strip().strip('"')
        return RuntimeInfo(
            name=self.name,
            version=version,
            isolation="one lightweight Linux VM per container (Virtualization.framework), own guest kernel",
            details={"kernel": kernel},
        )

    def ensure_ready(self) -> None:
        if _cli("ls", check=False).returncode != 0:
            _cli("system", "start", "--disable-kernel-install", "--timeout", "60")

    def build_image(self, context: str, containerfile: str, tag: str, build_args: dict[str, str],
                    no_cache: bool = False) -> None:
        args = ["build", "--progress", "plain", "-f", containerfile, "-t", tag]
        for key, value in build_args.items():
            args += ["--build-arg", f"{key}={value}"]
        if SOURCE_DATE_EPOCH in build_args:
            # BuildKit sets config and history times from the build arg; this
            # exporter option clamps file times in the layers too.
            args += ["--output", "type=oci,rewrite-timestamp=true"]
        if no_cache:
            args.append("--no-cache")
        _cli(*args, context, timeout=1800)

    def image_digest(self, ref: str) -> str:
        data = json.loads(_cli("image", "inspect", ref).stdout)
        return data[0]["configuration"]["descriptor"]["digest"]

    def image_exists(self, ref: str) -> bool:
        return _cli("image", "inspect", ref, check=False).returncode == 0

    def create_network(self, name: str, labels: dict[str, str], ports: HostPorts, image: str) -> NetworkInfo:
        # The host is the network's gateway, so the cell reaches every host port
        # directly; the in-cell guard narrows that to `ports`.
        # The network goes inside the factory's cell range (host_network.json),
        # which the host firewall layer follows (0018).
        subnet_v4, subnet_v6 = self._free_subnets()
        args = ["network", "create", "--internal", "--subnet", subnet_v4, "--subnet-v6", subnet_v6]
        for key, value in labels.items():
            args += ["--label", f"{key}={value}"]
        _cli(*args, name)
        status = json.loads(_cli("network", "inspect", name).stdout)[0]["status"]
        return NetworkInfo(name=name, subnet=status["ipv4Subnet"], host_ip=status["ipv4Gateway"],
                           peer_subnet=status["ipv4Subnet"])

    def _free_subnets(self) -> tuple[str, str]:
        config = host_firewall.load()
        data = json.loads(_cli("network", "ls", "--format", "json").stdout or "[]")
        used = {n.get("status", {}).get("ipv4Subnet") for n in data}
        for index in range(config.pool_size()):
            v4, v6 = config.run_subnets(index)
            if v4 not in used:
                return v4, v6
        raise AppleContainerError(f"every cell subnet in {config.cell_subnets_v4} is in use")

    def delete_network(self, name: str) -> None:
        for _ in range(20):
            if _cli("network", "delete", name, check=False).returncode == 0:
                return
            time.sleep(0.5)  # network is busy until the last VM is gone
        _cli("network", "delete", name)

    def start_cell(self, spec: CellSpec) -> str:
        # A MAC under the factory's prefix: the cell's IPv6 link-local address then falls
        # in the range the host firewall's cell table holds (C3).
        egress = spec.network == NETWORK_EGRESS  # a build cell (0044): the runtime's default network, outside the cell range
        network = spec.network if spec.network == NETWORK_NONE else "default" if egress \
            else f"{spec.network},mac={host_firewall.load().cell_mac()}"
        args = ["run", "-d", "--init", "--name", spec.name, "--network", network,
                "--cpus", str(spec.cpus), "--memory", spec.memory, "--cap-drop", "ALL"]
        for cap in spec.cap_add or INIT_CAPABILITIES:
            args += ["--cap-add", cap]
        if spec.nested_namespaces:
            args += ["--cap-add", NAMESPACE_CAPABILITY]
        if spec.dns:
            args += ["--dns", spec.dns]
        elif not egress:
            args += ["--no-dns"]
        if spec.read_only_root:
            args.append("--read-only")
        for path in spec.tmpfs:
            args += ["--tmpfs", path]
        for mount in spec.mounts:
            option = ",readonly" if mount.read_only else ""
            args += ["--mount", f"type=bind,source={mount.source},target={mount.target}{option}"]
        for key, value in spec.env.items():
            args += ["-e", f"{key}={value}"]
        for key, value in spec.labels.items():
            args += ["--label", f"{key}={value}"]
        _cli(*args, spec.image, *spec.command)
        return spec.name

    def _inspect(self, cell: str) -> dict | None:
        proc = _cli("inspect", cell, check=False)
        if proc.returncode != 0:
            return None
        data = json.loads(proc.stdout or "[]")
        return data[0] if data else None

    def state(self, cell: str) -> str:
        data = self._inspect(cell)
        if data is None:
            return STATE_ABSENT
        return STATE_RUNNING if data["status"].get("state") == "running" else STATE_STOPPED

    def cell_ip(self, cell: str) -> str | None:
        data = self._inspect(cell)
        if not data:
            return None
        for network in data["status"].get("networks", []):
            return network.get("ipv4Address", "").split("/")[0] or None
        return None

    def logs(self, cell: str) -> str:
        proc = _cli("logs", cell, check=False)
        return proc.stdout + proc.stderr

    def has_host_bridge(self) -> bool:
        return True

    def host_bridge(self, net: NetworkInfo) -> str:
        # vmnet creates the bridge when the first cell attaches, so look for it after the
        # start; the host's address on it is the network's gateway.
        deadline = time.monotonic() + BRIDGE_WAIT_S
        while True:
            bridge = host_firewall.bridge_for(net.host_ip)
            if bridge or time.monotonic() > deadline:
                return bridge
            time.sleep(0.1)

    def exec(self, cell: str, argv: list[str], user: str = "0") -> str:
        return _cli("exec", "--user", user, cell, *argv, timeout=60).stdout

    def run(self, cell: str, argv: list[str], user: str, timeout_s: float, max_output: int = DEFAULT_MAX_OUTPUT) -> ExecResult:
        return run_bounded([CLI, "exec", "--user", user, cell, *argv], timeout_s=timeout_s, tail_bytes=max_output)

    def kill(self, cell: str) -> None:
        _cli("kill", cell, check=False)

    def remove(self, cell: str) -> None:
        _cli("delete", "--force", cell, check=False)

    def memory_bytes(self, cell: str) -> int | None:
        proc = _cli("stats", "--no-stream", "--format", "json", cell, check=False)
        try:
            return json.loads(proc.stdout)[0]["memoryUsageBytes"]
        except (json.JSONDecodeError, IndexError, KeyError):
            return None

    def list_cells(self, label_value: str) -> list[str]:
        data = json.loads(_cli("ls", "-a", "--format", "json").stdout or "[]")
        return [c["id"] for c in data if c["configuration"].get("labels", {}).get(LABEL_KEY) == label_value]

    def list_networks(self, label_value: str) -> list[str]:
        data = json.loads(_cli("network", "ls", "--format", "json").stdout or "[]")
        return [n["id"] for n in data if n["configuration"].get("labels", {}).get(LABEL_KEY) == label_value]

    def host_processes(self, cell: str) -> list[str]:
        proc = subprocess.run(["pgrep", "-fl", cell], capture_output=True, text=True)
        return [line for line in proc.stdout.splitlines() if "pgrep" not in line]

    def other_leftovers(self, label_value: str) -> dict[str, list[str]]:
        return {}  # no volumes or pods: cells use bind mounts and tmpfs only
