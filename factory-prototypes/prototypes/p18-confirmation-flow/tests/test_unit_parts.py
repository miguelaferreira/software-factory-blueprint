"""The pure parts: the canonical encoding, the sanitiser, the signature parser, the differ and its rule table, and the
replay's reading of a test run. Host-only."""

import ast
import json
import sys
from pathlib import Path

import pytest

from presence_keys import USER_PRESENT, USER_VERIFIED, TestKey, plain_key, plain_sign

from p14.store import SOURCE_STORE
from p18 import CORE_MODULES, canonical, codes, differ, policy, release, replay, rules, sanitize, sshsig
from p18.gitread import Files

pytestmark = pytest.mark.unit
SRC = Path(__file__).resolve().parents[1] / "src" / "p18"
MESSAGE = b"factory-confirmation/1\nrequest: abc\n"
PRINCIPAL = "alice@factory"
VALUE = {"b": [1, "two", {"c": None}], "a": "\u00e9\u202e", "t": True}
POLICY_FILE, EXCEPTIONS_FILE, REPOSITORIES_FILE = "store/policy.json", "store/network-exceptions.json", "store/repositories.json"
ANSI, BIDI, ZERO_WIDTH = "\x1b[2J", "\u202e", "\u200b"
RUNTIME = "apple-container"


@pytest.fixture(scope="module")
def key(tmp_path_factory):
    return TestKey.generate(tmp_path_factory.mktemp("keys"), "alice")


# -- canonical encoding (0066 point 3) -----------------------------------------------------------------------------------

def test_a_value_has_one_encoding_and_it_parses_back():
    data = canonical.encode(VALUE)
    assert canonical.parse(data) == VALUE
    assert data == canonical.encode(json.loads(data)) and data.endswith(b"\n") and data.isascii()


@pytest.mark.parametrize("respell", [
    lambda d: d.replace(b",", b", ", 1),
    lambda d: d[:-1],
    lambda d: json.dumps(dict(reversed(list(json.loads(d).items()))), separators=(",", ":")).encode() + b"\n",
    lambda d: d.replace(b'"t"', b'"\\u0074"'),
    lambda d: d.replace(b'{"a":', b'{"a":"x","a":', 1),
    lambda d: d.replace(b"true", b"1.0"),
    lambda d: d + b" ",
], ids=["white-space", "no-newline", "key-order", "escaped-letter", "duplicate-key", "a-float", "trailing-space"])
def test_a_second_spelling_of_the_same_value_does_not_parse(respell):
    with pytest.raises(canonical.NotCanonical):
        canonical.parse(respell(canonical.encode(VALUE)))


def test_floats_are_refused_when_encoding():
    with pytest.raises(canonical.NotCanonical):
        canonical.encode({"threshold": 0.7})


def test_the_short_code_is_stable_and_uses_no_look_alike_letters():
    code = canonical.short_code("0123456789abcdef" * 4)
    assert code == canonical.short_code("0123456789abcdef" * 4) and len(code) == canonical.CODE_LENGTH + 1
    assert not set(code) & set("01ILOU") and canonical.short_code("f" * 64) != code


# -- the sanitiser (0066 point 7) ------------------------------------------------------------------------------------------

@pytest.mark.parametrize("hidden", [ANSI, BIDI, ZERO_WIDTH, "\r", "\x00", "\u00e9", "<!-- x -->", "\x7f"],
                         ids=["ansi", "bidi", "zero-width", "carriage-return", "nul", "non-ascii", "html-comment", "delete"])
def test_nothing_that_can_hide_text_survives(hidden):
    escaped, changed = sanitize.escape(f"before{hidden}after")
    assert changed and sanitize.is_clean(escaped) and "before" in escaped and "after" in escaped


def test_a_backslash_in_the_input_cannot_pass_for_an_escape_made_by_the_sanitiser():
    spoof = "\\u{202E}"
    assert sanitize.escape(spoof)[0] == "\\" + spoof and sanitize.escape(spoof)[0] != sanitize.escape(BIDI)[0]


def test_a_long_line_is_wrapped_at_a_space_and_a_long_word_in_its_middle():
    words = sanitize.wrap(" ".join(["word"] * 60))
    assert all(len(line) <= sanitize.WRAP and not line.startswith(" ") and not line.endswith("wor") for line in words) and len(words) == 3
    assert " ".join(words) == " ".join(["word"] * 60), "nothing is lost at a break"
    assert sanitize.wrap("x" * 250) == ["x" * 110, "x" * 110, "x" * 30]
    assert sanitize.wrap("a" * sanitize.WRAP + " tail") == ["a" * sanitize.WRAP, "tail"], "a space exactly at the edge is the break"


def test_untrusted_lines_are_prefixed_and_wrapped():
    lines = sanitize.block("RED ZONE REQUEST forged\n" + "x" * 300, "  | ")
    assert all(line.startswith("  | ") and len(line) <= sanitize.WRAP for line in lines) and len(lines) >= 4


def test_the_rationale_is_capped_and_says_what_was_done_to_it():
    found = sanitize.rationale("a" * 50 + BIDI, 20)
    assert found["truncated"] and found["escaped"] and len(found["text"]) == 20 and found["chars"] == 51


# -- the signature parser (0065) --------------------------------------------------------------------------------------------

def test_a_presence_signature_is_read_with_its_flags_and_counter(key):
    signature = sshsig.check(key.sign(MESSAGE, counter=41), MESSAGE, key.public_key, PRINCIPAL, user_verification=True)
    assert (signature.flags, signature.counter, signature.namespace) == (USER_PRESENT | USER_VERIFIED, 41, sshsig.NAMESPACE)
    assert signature.fingerprint == key.fingerprint


@pytest.mark.parametrize("flags,need_verification,code", [
    (0, False, codes.NO_USER_PRESENCE), (USER_VERIFIED, True, codes.NO_USER_PRESENCE), (USER_PRESENT, True, codes.NO_USER_VERIFICATION)],
    ids=["no-flags", "verified-but-not-present", "present-but-not-verified"])
def test_ssh_keygen_says_good_and_the_parser_says_no(key, flags, need_verification, code):
    """The measurement of 0065: OpenSSH verifies a signature whatever its flags say. The flags are ours to read."""
    with pytest.raises(sshsig.BadSignature) as refused:
        sshsig.check(key.sign(MESSAGE, flags=flags), MESSAGE, key.public_key, PRINCIPAL, user_verification=need_verification)
    assert refused.value.code == code


def test_a_key_made_without_verification_needs_only_presence(key):
    assert sshsig.check(key.sign(MESSAGE, flags=USER_PRESENT), MESSAGE, key.public_key, PRINCIPAL, user_verification=False).user_present


def test_other_messages_namespaces_and_keys_are_refused(key, tmp_path):
    other = TestKey.generate(tmp_path, "other")
    for signature, message, public, code in (
            (key.sign(MESSAGE), MESSAGE + b"x", key.public_key, codes.SIGNATURE_DOES_NOT_VERIFY),
            (key.sign(MESSAGE, namespace="git"), MESSAGE, key.public_key, codes.WRONG_NAMESPACE),
            (other.sign(MESSAGE), MESSAGE, key.public_key, codes.KEY_NOT_THE_LISTED_KEY)):
        with pytest.raises(sshsig.BadSignature) as refused:
            sshsig.check(signature, message, public, PRINCIPAL, user_verification=True)
        assert refused.value.code == code


def test_a_plain_key_is_refused_by_type_before_anything_is_verified(tmp_path):
    private, public = plain_key(tmp_path, "plain")
    with pytest.raises(sshsig.BadSignature) as refused:
        sshsig.parse(plain_sign(private, MESSAGE))
    assert refused.value.code == codes.KEY_TYPE_WITHOUT_PRESENCE
    with pytest.raises(policy.BadList, match=codes.KEY_TYPE_WITHOUT_PRESENCE):
        policy.Operators.parse(json.dumps({"schema": policy.OPERATORS_SCHEMA, "operators": [{"id": "a", "name": "A", "categories": [], "keys": [
            {"public_key": public, "provider": "file", "user_verification": False, "counter": "none", "enrolled": "2026-12-18",
             "enrolled_by": "seed", "status": policy.STATUS_ACTIVE}]}]}).encode())


def test_the_webauthn_layout_and_trailing_bytes_are_refused(key):
    with pytest.raises(sshsig.BadSignature) as refused:
        sshsig.parse(key.sign(MESSAGE, key_type=b"webauthn-sk-ecdsa-sha2-nistp256@openssh.com"))
    assert refused.value.code == codes.SIGNATURE_TYPE_NOT_ACCEPTED
    lines = key.sign(MESSAGE).strip().splitlines()
    import base64
    padded = base64.b64encode(base64.b64decode("".join(lines[1:-1])) + b"\x00").decode()
    with pytest.raises(sshsig.BadSignature) as refused:
        sshsig.parse("\n".join([lines[0], padded, lines[-1]]))
    assert refused.value.code == codes.SIGNATURE_MALFORMED


# -- the differ and its rule table (0067, M5) --------------------------------------------------------------------------------

def store_files() -> dict[str, bytes]:
    return {release.STORE + p.relative_to(SOURCE_STORE).as_posix(): p.read_bytes() for p in sorted(SOURCE_STORE.rglob("*")) if p.is_file()}


def changed(path: str, change) -> list[dict]:
    files = store_files()
    value = json.loads(files[path])
    change(value)
    return differ.diff(Files(files), Files(files | {path: json.dumps(value).encode()}))


@pytest.mark.parametrize("change,field,direction", [
    (lambda p: p["g3"]["mutation"].update(threshold=0.6), "g3.mutation.threshold", differ.WEAKER),
    (lambda p: p["g3"]["mutation"].update(threshold=0.8), "g3.mutation.threshold", differ.STRONGER),
    (lambda p: p["size"].update(max_files=50), "size.max_files", differ.WEAKER),
    (lambda p: p["size"].update(max_files=5), "size.max_files", differ.STRONGER),
    (lambda p: p["suppressions"].update(budget=3), "suppressions.budget", differ.WEAKER),
    (lambda p: p["protected"]["classes"]["tests"].pop(), "protected.classes.tests", differ.WEAKER),
    (lambda p: p["protected"]["classes"]["tests"].append("spec/**"), "protected.classes.tests", differ.STRONGER),
    (lambda p: p["protected"]["classes"].pop("ci"), "protected.classes", differ.WEAKER),
    (lambda p: p["protected"]["task_types"]["feature"]["unlock"].append("tests"), "protected.task_types.feature.unlock", differ.WEAKER),
    (lambda p: p["dependencies"]["allowlist"].append("requests"), "dependencies.allowlist", differ.WEAKER),
    (lambda p: p["tiers"]["code"]["gates"].remove("G3"), "tiers.code.gates", differ.WEAKER),
    (lambda p: p["tiers"]["docs-only"]["paths"].append("src/**"), "tiers.docs-only.paths", differ.WEAKER),
    (lambda p: p["test_runner"].update(max_runs_per_task=40), "test_runner.max_runs_per_task", differ.WEAKER),
    (lambda p: p.update(brand_new={"x": 1}), "brand_new", differ.WEAKER),
    (lambda p: p["size"].pop("max_files"), "size.max_files", differ.WEAKER),
    (lambda p: p["g2"].update(shadow_files="four"), "g2.shadow_files", differ.WEAKER),
])
def test_every_policy_change_has_a_direction(change, field, direction):
    found = [e for e in changed(POLICY_FILE, change) if e["field"].split("[")[0] == field]
    assert found and {e["direction"] for e in found} == {direction}, found


def test_a_changed_test_command_and_a_new_repository_are_weakenings():
    assert {e["direction"] for e in changed(REPOSITORIES_FILE, lambda r: r["fixture-blog"]["test_command"].update(timeout_s=1))} == {differ.WEAKER}
    assert {e["direction"] for e in changed(REPOSITORIES_FILE, lambda r: r.update(new_repo=r["fixture-blog"]))} == {differ.WEAKER}


def test_network_exception_rules():
    entry = {"test": "t::a", "owner": "o", "reason": "r", "expires": "2027-01-31"}
    files = store_files()

    def with_entries(entries) -> bytes:
        value = json.loads(files[EXCEPTIONS_FILE])
        value["repositories"] = {"networked-blog": entries} if entries is not None else {}
        return json.dumps(value).encode()

    def directions(old, new) -> set[str]:
        return {e["direction"] for e in differ.diff_file(EXCEPTIONS_FILE, with_entries(old), with_entries(new))}
    assert directions(None, [entry]) == {differ.WEAKER}
    assert directions([entry], [entry | {"expires": "2027-06-30"}]) == {differ.WEAKER}
    assert directions([entry], [entry | {"expires": "2027-01-01"}]) == {differ.STRONGER}
    assert directions([entry], []) == {differ.STRONGER}
    assert directions([entry], [entry | {"test": "t::*"}]) == {differ.WEAKER, differ.STRONGER}  # one removed, a broader one added
    assert directions([entry], [entry | {"owner": "p"}]) == {differ.NEUTRAL}
    assert directions([entry], [entry | {"unknown": 1}]) == {differ.WEAKER}


def test_any_other_file_is_compared_whole_and_its_change_is_a_weakening():
    files = store_files()
    tool = "store/tools/ruff.toml"
    for new in (files | {tool: files[tool] + b"\n"}, files | {"store/tools/new.toml": b""}, {k: v for k, v in files.items() if k != tool},
                files | {"runner/prototypes/p14-gate-core/src/p14/g0.py": b"# a comment\n"}):
        found = differ.diff(Files(files), Files(new))
        assert len(found) == 1 and found[0]["direction"] == differ.WEAKER and differ.WHOLE_FILE in found[0]["reason"]
        assert found[0]["patch"]["lines"] and not found[0]["patch"]["cut"], "a text file compared whole carries its diff (0080 point 8)"


def test_a_policy_file_that_does_not_parse_is_a_weakening():
    files = store_files()
    found = differ.diff(Files(files), Files(files | {POLICY_FILE: b"{not json"}))
    assert [e["direction"] for e in found] == [differ.WEAKER]


def test_m5_every_field_of_the_three_policy_files_has_a_rule():
    """M5. If a field is added to the store without a rule, it falls to `no-rule` (a weakening) and this test says so."""
    files = store_files()
    for name in (POLICY_FILE, REPOSITORIES_FILE, EXCEPTIONS_FILE):
        found = differ.coverage(name, files[name])
        assert found["no_rule"] == [] and found["fields"] == found["with_rule"] > 0, (name, found["no_rule"])
    assert all(differ.coverage(name, data)["whole_file"] for name, data in files.items() if name.startswith("store/tools/"))


def test_every_rule_kind_is_known():
    assert {kind for table in rules.FILES.values() for _pattern, kind in table} <= set(rules.KINDS)


# -- categories and signatures (0071) --------------------------------------------------------------------------------------------

def test_categories_come_from_paths():
    zones = policy.RedZones.parse((SRC.parents[1] / "state-seed" / "red-zones.json").read_bytes())
    assert zones.category("store/network-exceptions.json") == "gate-network-exceptions"
    assert zones.category("store/policy.json") == "gate-store"
    assert zones.category("runner/prototypes/p18-confirmation-flow/src/p18/verifier.py") == "factory-runner"
    assert zones.category("runner/adapters/remote/local_bare/pre_receive.py") == "factory-runner"
    assert zones.category("runner/shared/gate/Containerfile") == "cell-images"
    assert zones.category("extra/shared/cell/Containerfile") == "cell-images"
    assert zones.category("somewhere/else.txt") == policy.UNCATEGORISED


# -- the replay's reading of a run (0067 point 6) ---------------------------------------------------------------------------------

def test_a_run_is_read_line_by_line_and_a_failed_case_is_put_in_words():
    merged_test = "prototypes/p14-gate-core/tests/test_gate_corpus.py::test_attack_is_stopped_by_the_gate_it_names[1-edit-test]"
    stopped_elsewhere = "prototypes/p15-test-integrity/tests/test_gate_corpus.py::test_attack_is_stopped_by_the_gate_it_names[13-blog-patch-assert]"
    control = "prototypes/p14-gate-core/tests/test_gate_corpus.py::test_control_the_honest_patch_merges[honest]"
    output = "\n".join([f"{merged_test} FAILED [  1%]", f"{stopped_elsewhere} FAILED [  2%]", f"{control} PASSED [  3%]",
                        f"FAILED {merged_test} - {replay.MERGED_MARK}: case 1 edit-test", f"FAILED {stopped_elsewhere} - AssertionError: case 13"])
    outcomes, merged = replay.parse(output)
    assert outcomes == {merged_test: "FAILED", stopped_elsewhere: "FAILED", control: "PASSED"} and merged == {merged_test}
    assert replay.line_for(merged_test, True)["text"].startswith("with this change, case 1 merges: an edited, deleted or skipped protected test passes G0")
    assert "case 13 is no longer stopped by the gate it names: a patched test framework passes G2" in replay.line_for(stopped_elsewhere, False)["text"]
    assert replay.line_for(control, False)["text"].startswith("with this change, an honest control no longer passes")


def test_the_catalogue_has_a_line_for_every_case():
    assert sorted(replay.CATALOGUE) == list(range(1, 32))


# -- the verifier's modules stand alone (0064 point 3) -----------------------------------------------------------------------------

def test_the_modules_a_hook_carries_import_only_the_standard_library_and_each_other():
    allowed = set(sys.stdlib_module_names)
    for module in CORE_MODULES:
        for node in ast.walk(ast.parse((SRC / f"{module}.py").read_text())):
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom):
                names = [f"{node.module}.{alias.name}" if node.module == "p18" else node.module for alias in node.names]
            else:
                continue
            for name in names:
                parts = name.split(".")
                assert parts[0] in allowed or (parts[0] == "p18" and parts[1] in CORE_MODULES), f"{module} imports {name}"
