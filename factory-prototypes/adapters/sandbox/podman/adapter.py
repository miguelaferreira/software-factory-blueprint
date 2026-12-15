"""Podman as the sandbox runtime. STATUS: written, NOT tested.

Podman is the second candidate on the longlist (docs/decisions/0001). It is
not installed on the reference machine, so this adapter has never run; it
exists to keep the interface honest. Before use it must pass the same
conformance and containment suites (`make p1-stub RUNTIME=podman`).

Differences from Apple container that matter for containment:
  * on macOS every container shares ONE Linux VM (podman machine), so cells
    share a kernel: weaker isolation than one VM per cell;
  * `--internal` networks are bridge networks inside that VM; the host side is
    reached through the machine's gvproxy, so the host-address check in the
    orchestrator must be re-validated.
"""

from __future__ import annotations

import json
import subprocess

from adapters.sandbox.interface import (
    LABEL_KEY,
    STATE_ABSENT,
    STATE_RUNNING,
    STATE_STOPPED,
    CellSpec,
    NetworkInfo,
    RuntimeInfo,
)

CLI = "podman"
INIT_CAPABILITIES = ["NET_ADMIN", "CHOWN", "FOWNER", "DAC_OVERRIDE", "SYSLOG", "SETUID", "SETGID", "SETPCAP", "KILL"]


def _cli(*args: str, check: bool = True, timeout: float = 600) -> subprocess.CompletedProcess:
    proc = subprocess.run([CLI, *args], capture_output=True, text=True, timeout=timeout)
    if check and proc.returncode != 0:
        raise RuntimeError(f"{CLI} {' '.join(args)} failed: {proc.stderr.strip()}")
    return proc


class PodmanRuntime:
    name = "podman"

    def info(self) -> RuntimeInfo:
        data = json.loads(_cli("version", "--format", "json").stdout)
        return RuntimeInfo(self.name, data.get("Client", {}).get("Version", "unknown"),
                           "containers in one shared Linux VM (podman machine)", {})

    def ensure_ready(self) -> None:
        _cli("info")

    def build_image(self, context, containerfile, tag, build_args):
        args = ["build", "-f", containerfile, "-t", tag]
        for key, value in build_args.items():
            args += ["--build-arg", f"{key}={value}"]
        _cli(*args, context, timeout=1800)

    def image_digest(self, ref: str) -> str:
        return json.loads(_cli("image", "inspect", ref).stdout)[0]["Digest"]

    def image_exists(self, ref: str) -> bool:
        return _cli("image", "exists", ref, check=False).returncode == 0

    def create_network(self, name, labels) -> NetworkInfo:
        args = ["network", "create", "--internal"]
        for key, value in labels.items():
            args += ["--label", f"{key}={value}"]
        _cli(*args, name)
        data = json.loads(_cli("network", "inspect", name).stdout)[0]
        subnet = data["subnets"][0]
        return NetworkInfo(name, subnet["subnet"], subnet["gateway"])

    def delete_network(self, name):
        _cli("network", "rm", "-f", name)

    def start_cell(self, spec: CellSpec) -> str:
        args = ["run", "-d", "--init", "--name", spec.name, "--network", spec.network, "--cpus", str(spec.cpus),
                "--memory", spec.memory, "--cap-drop", "ALL"]
        for cap in spec.cap_add or INIT_CAPABILITIES:
            args += ["--cap-add", cap]
        args += ["--dns", spec.dns] if spec.dns else ["--dns", "none"]
        if spec.read_only_root:
            args.append("--read-only")
        for path in spec.tmpfs:
            args += ["--tmpfs", path]
        for mount in spec.mounts:
            args += ["-v", f"{mount.source}:{mount.target}:{'ro' if mount.read_only else 'rw'}"]
        for key, value in spec.env.items():
            args += ["-e", f"{key}={value}"]
        for key, value in spec.labels.items():
            args += ["--label", f"{key}={value}"]
        _cli(*args, spec.image, *spec.command)
        return spec.name

    def state(self, cell):
        proc = _cli("inspect", cell, check=False)
        if proc.returncode != 0:
            return STATE_ABSENT
        return STATE_RUNNING if json.loads(proc.stdout)[0]["State"]["Running"] else STATE_STOPPED

    def cell_ip(self, cell):
        data = json.loads(_cli("inspect", cell).stdout)[0]
        for network in data["NetworkSettings"]["Networks"].values():
            return network.get("IPAddress")
        return None

    def logs(self, cell):
        proc = _cli("logs", cell, check=False)
        return proc.stdout + proc.stderr

    def kill(self, cell):
        _cli("kill", cell, check=False)

    def remove(self, cell):
        _cli("rm", "-f", cell, check=False)

    def memory_bytes(self, cell):
        proc = _cli("stats", "--no-stream", "--format", "json", cell, check=False)
        try:
            return int(json.loads(proc.stdout)[0]["mem_usage_bytes"])
        except (json.JSONDecodeError, IndexError, KeyError, ValueError):
            return None

    def list_cells(self, label_value):
        out = _cli("ps", "-a", "--filter", f"label={LABEL_KEY}={label_value}", "--format", "{{.Names}}").stdout
        return out.split()

    def list_networks(self, label_value):
        out = _cli("network", "ls", "--filter", f"label={LABEL_KEY}={label_value}", "--format", "{{.Name}}").stdout
        return out.split()

    def host_processes(self, cell):
        return []  # cells live inside the shared machine VM, not as host processes
