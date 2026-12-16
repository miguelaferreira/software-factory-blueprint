"""B5: is the cell image reproducible? Build it twice from scratch and compare digests.

    FACTORY_RUNTIME=apple-container|podman python -m p1.rebuild

Each build skips the cache, so every layer is built again: apt from the
Debian snapshot, npm from the lock files. Both carry the BOM's source date,
so timestamps cannot tell them apart. Writes
<stamp>-image-rebuild-<runtime>.json beside the other records.
"""
from __future__ import annotations

import os
import sys
import time

from adapters.sandbox.apple_container.adapter import AppleContainerRuntime
from adapters.sandbox.podman.adapter import PodmanRuntime
from factory import cell_bom, manifest
from factory.measure import write_record
from factory.orchestrator import CELL_CONTEXT, CONTAINERFILE, ROOT, image_tag
from p1.session import MEASUREMENTS_DIR

RUNTIME_ENV = "FACTORY_RUNTIME"
RUNTIMES = {AppleContainerRuntime.name: AppleContainerRuntime, PodmanRuntime.name: PodmanRuntime}
KIND = "image-rebuild"
BUILDS = 2
REBUILD_TAG_SUFFIX = "-rebuild-{n}"


def rebuild(runtime) -> dict:
    build_args = cell_bom.build_args()
    base_tag = image_tag(build_args)
    builds = []
    for n in range(1, BUILDS + 1):
        tag = base_tag + REBUILD_TAG_SUFFIX.format(n=n)
        started = time.monotonic()
        runtime.build_image(str(CELL_CONTEXT), str(CONTAINERFILE), tag, build_args, no_cache=True)
        builds.append({"tag": tag, "digest": runtime.image_digest(tag), "seconds": round(time.monotonic() - started, 1)})
    info = runtime.info()
    return {
        "kind": KIND,
        "measured": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "conditions": {
            "factory_setup": manifest.git_state(ROOT),
            "machine": manifest.machine_class(),
            "sandbox_runtime": {"name": info.name, "version": info.version, **info.details},
            "build_args": build_args,
            "no_cache": True,
        },
        "bom": cell_bom.bom(),
        "builds": builds,
        "digests_match": len({b["digest"] for b in builds}) == 1,
    }


def main() -> int:
    name = os.environ.get(RUNTIME_ENV, AppleContainerRuntime.name)
    if name not in RUNTIMES:
        print(f"{RUNTIME_ENV}={name}: expected one of {sorted(RUNTIMES)}", file=sys.stderr)
        return 2
    runtime = RUNTIMES[name]()
    runtime.ensure_ready()
    record = rebuild(runtime)
    path = write_record(MEASUREMENTS_DIR, f"{KIND}-{name}", record)
    for b in record["builds"]:
        print(b["tag"], b["digest"], f"{b['seconds']} s")
    print(f"digests match: {record['digests_match']}; wrote {path}")
    return 0 if record["digests_match"] else 1


if __name__ == "__main__":
    sys.exit(main())
