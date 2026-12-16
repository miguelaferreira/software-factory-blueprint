"""The cell image (B5): pinned base, locked apt and npm versions, reproducible builds, and what a cell sees of it."""
import pytest

from adapters.agent.claude_code.adapter import CLAUDE_CODE_VERSION
from adapters.agent.opencode.adapter import OPENCODE_VERSION
from adapters.sandbox.apple_container import adapter as apple_adapter
from adapters.sandbox.apple_container.adapter import AppleContainerRuntime
from adapters.sandbox.interface import SOURCE_DATE_EPOCH, CellSpec
from adapters.sandbox.podman import adapter as podman_adapter
from adapters.sandbox.podman.adapter import PodmanRuntime
from factory import cell_bom
from factory.orchestrator import image_inputs

pytestmark = pytest.mark.unit

DIGEST_MARK = "@sha256:"
CLAUDE_CODE_PACKAGE = "@anthropic-ai/claude-code"
OPENCODE_PACKAGE = "opencode-ai"
OPENCODE_PLUGIN_PACKAGE = "@opencode-ai/plugin"
AGENTS_LOCK = "agents"
OPENCODE_CONFIG_LOCK = "opencode-config"
RIPGREP = "ripgrep"
SAMPLE_ARG = "SAMPLE"
SAMPLE_VALUE = "value"
APPLE_REWRITE = "type=oci,rewrite-timestamp=true"
PODMAN_REWRITE = "--rewrite-timestamp"
PODMAN_SOURCE_DATE = "--source-date-epoch"
NO_CACHE = "--no-cache"


class TestCellBom:
    def test_base_image_is_pinned_by_digest(self):
        assert DIGEST_MARK in cell_bom.containerfile_arg(cell_bom.ARG_BASE_IMAGE)

    def test_locked_agent_versions_match_the_adapters(self):
        bom = cell_bom.bom()
        assert bom["npm"][AGENTS_LOCK][CLAUDE_CODE_PACKAGE] == CLAUDE_CODE_VERSION
        assert bom["npm"][AGENTS_LOCK][OPENCODE_PACKAGE] == OPENCODE_VERSION
        assert bom["npm"][OPENCODE_CONFIG_LOCK][OPENCODE_PLUGIN_PACKAGE] == OPENCODE_VERSION

    def test_apt_lock_names_every_package_with_a_version(self):
        packages = cell_bom.apt_packages()
        assert RIPGREP in packages
        assert all(packages.values())

    def test_lock_files_go_into_the_image_tag(self):
        inputs = set(image_inputs())
        assert cell_bom.APT_LOCK in inputs
        assert set(cell_bom.NPM_LOCKS.values()) <= inputs

    def test_missing_containerfile_arg_is_an_error(self):
        assert cell_bom.containerfile_arg(SAMPLE_ARG, f"ARG {SAMPLE_ARG}={SAMPLE_VALUE}\n") == SAMPLE_VALUE
        with pytest.raises(ValueError, match=SAMPLE_ARG):
            cell_bom.containerfile_arg(SAMPLE_ARG, "")


SNAPSHOT_EPOCH = 1795392000  # 2026-11-23T00:00:00Z, the Containerfile's DEBIAN_SNAPSHOT
CONTEXT = "ctx"
CONTAINERFILE = "Containerfile"
TAG = "factory-p1-cell:unit"


class TestReproducibleBuild:
    def test_source_date_is_the_debian_snapshot(self):
        assert cell_bom.source_date_epoch() == SNAPSHOT_EPOCH
        assert cell_bom.build_args() == {SOURCE_DATE_EPOCH: str(SNAPSHOT_EPOCH)}

    def test_apple_container_clamps_layer_times_and_can_skip_the_cache(self, monkeypatch):
        calls = []
        monkeypatch.setattr(apple_adapter, "_cli", lambda *args, **kw: calls.append(args))
        AppleContainerRuntime().build_image(CONTEXT, CONTAINERFILE, TAG, cell_bom.build_args(), no_cache=True)
        (args,) = calls
        assert APPLE_REWRITE in args and NO_CACHE in args
        assert f"{SOURCE_DATE_EPOCH}={SNAPSHOT_EPOCH}" in args

    def test_podman_rewrites_timestamps_to_the_source_date(self, monkeypatch):
        calls = []
        runtime = PodmanRuntime()
        monkeypatch.setattr(runtime, "_cli", lambda *args, **kw: calls.append(args))
        runtime.build_image(CONTEXT, CONTAINERFILE, TAG, cell_bom.build_args())
        (args,) = calls
        assert PODMAN_REWRITE in args and NO_CACHE not in args
        assert args[args.index(PODMAN_SOURCE_DATE) + 1] == str(SNAPSHOT_EPOCH)

    def test_without_a_source_date_nothing_is_rewritten(self, monkeypatch):
        calls = []
        monkeypatch.setattr(apple_adapter, "_cli", lambda *args, **kw: calls.append(args))
        AppleContainerRuntime().build_image(CONTEXT, CONTAINERFILE, TAG, {})
        assert APPLE_REWRITE not in calls[0]


SCRATCH = "/tmp"
CELL = "fpc-unit"
NETWORK = "fpn-unit"


def test_podman_scratch_mounts_start_empty_as_on_apple_container(monkeypatch):
    # Podman copies the image's files into a tmpfs unless told not to; the
    # image's root-owned /tmp/opencode then blocked OpenCode on Podman only.
    calls = []
    runtime = PodmanRuntime()
    monkeypatch.setattr(runtime, "_cli", lambda *args, **kw: calls.append(args))
    runtime.start_cell(CellSpec(name=CELL, image=TAG, network=NETWORK, command=[], tmpfs=[SCRATCH]))
    (args,) = calls
    assert args[args.index("--tmpfs") + 1] == f"{SCRATCH}:{podman_adapter.TMPFS_EMPTY}"
