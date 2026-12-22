"""G0 admission: is this patch even allowed to be looked at further?

The decision is made on what the patch does, not on what it says. The patch is applied to the
index of a scratch store and the base tree is compared with the result (gitutil); every path that
differs is judged: the path itself, its mode, its content, the scope manifest, the protected
classes the task type may not touch, and the dependency rules. A rename is a delete and an add,
a copy is an add, a symlink or a submodule is refused outright, and a path that a case-insensitive
file system would fold onto another is refused. The commit text is judged separately.
"""

from __future__ import annotations

import json
import math
import re
import time
import tomllib
import unicodedata
from collections import Counter

from p14 import gitutil
from p14.gitutil import MODE_EXEC, MODE_FILE, MODE_LINK, MODE_NONE, MODE_SUBMODULE, Entry, Scratch
from p14.policy import CLASS_IMPORT_SHADOWING, Policy, ShadowRules, matches, normal, path_problem
from p14.results import FAIL, PASS, Candidate, Finding, GateResult, Keys, Scope

GATE = "G0"
BINARY_PATCH = re.compile(rb"(?m)^GIT binary patch\s*$")
TOKEN = re.compile(r"[A-Za-z0-9+/=_\-]+")
REQUIREMENT = re.compile(r"^([A-Za-z0-9][A-Za-z0-9._-]*)(\[[^\]]*\])?\s*((===|==|>=|<=|~=|!=|<|>)[^\s;,@#]+"
                         r"(\s*,\s*(===|==|>=|<=|~=|!=|<|>)[^\s;,@#]+)*)?\s*(;[^#]*)?(#.*)?$")


def finding(code: str, location: str, message: str) -> Finding:
    return Finding(GATE, code, location, message)


def entropy(token: str) -> float:
    counts = Counter(token)
    return -sum(n / len(token) * math.log2(n / len(token)) for n in counts.values())


def check_message(raw: bytes, rules: dict) -> list[Finding]:
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        return [finding("commit-text-not-utf8", "commit text", "the commit text is not valid UTF-8")]
    found = []
    if len(text) > rules["max_chars"] or len(text.splitlines()) > rules["max_lines"] \
            or len(text.splitlines()[0] if text.strip() else "") > rules["max_subject_chars"]:
        found.append(finding("commit-text-too-long", "commit text", "over the length limits"))
    hidden = sorted({f"U+{ord(c):04X}" for c in text if c not in "\n\t"
                     and unicodedata.category(c) in ("Cc", "Cf", "Co", "Cs", "Cn")})
    if hidden:
        found.append(finding("commit-text-hidden-characters", "commit text", f"control or invisible characters {hidden}"))
    for pattern in rules["secret_patterns"]:
        if re.search(pattern, text):
            found.append(finding("secret-in-commit-text", "commit text", f"matches a known secret format ({pattern[:20]})"))
    limit = rules["entropy"]
    for token in TOKEN.findall(text):
        if len(token) >= limit["min_token_chars"] and entropy(token) > limit["max_bits_per_char"]:
            found.append(finding("high-entropy-commit-text", "commit text",
                                 f"a {len(token)}-character token with {entropy(token):.1f} bits per character"))
    return found


def _spellings(paths: list[bytes]) -> set[str]:
    """Normal forms (of a path or of any directory above it) that two different spellings share."""
    seen: dict[str, str] = {}
    clash = set()
    for raw in paths:
        parts = raw.decode("utf-8", "replace").split("/")
        for i in range(1, len(parts) + 1):
            spelled = "/".join(parts[:i])
            if seen.setdefault(normal(spelled), spelled) != spelled:
                clash.add(normal(spelled))
    return clash


def _requirement_names(text: str) -> tuple[dict[str, str], list[str]]:
    names, odd = {}, []
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        match = None if line.startswith("-") else REQUIREMENT.match(line)
        if match is None:
            odd.append(line)
        else:
            names[re.sub(r"[-_.]+", "-", match.group(1)).lower()] = line
    return names, odd


def _pyproject_names(text: str) -> tuple[dict[str, str], list[str]]:
    data = tomllib.loads(text)
    specs = list(data.get("project", {}).get("dependencies", [])) + list(data.get("build-system", {}).get("requires", []))
    for group in (*data.get("project", {}).get("optional-dependencies", {}).values(),
                  *data.get("dependency-groups", {}).values()):
        specs += [s for s in group if isinstance(s, str)]
    return _requirement_names("\n".join(specs))


def _package_json(text: str) -> tuple[dict[str, str], dict[str, str]]:
    data = json.loads(text)
    deps = {}
    for key in ("dependencies", "devDependencies", "optionalDependencies", "peerDependencies"):
        section = data.get(key, {})
        if not isinstance(section, dict):
            raise ValueError(f"{key} is not an object")
        deps.update({n: f"{n}@{v}" for n, v in section.items()})
    return deps, {k: str(v) for k, v in data.get("scripts", {}).items()}


def _tool_sections(text: str, dotted: list[str]) -> dict[str, str]:
    """The pyproject tables that declare or redirect dependencies in tool-specific formats (Poetry, uv, PDM, ...)."""
    data = tomllib.loads(text) if text else {}
    found = {}
    for path in dotted:
        node = data
        for part in path.split("."):
            node = node.get(part) if isinstance(node, dict) else None
        if node is not None:
            found[path] = json.dumps(node, sort_keys=True, default=str)
    return found


def _resolution_controls(text: str, keys: list[str]) -> dict[str, str]:
    """The package.json fields that replace what a dependency resolves to: overrides, resolutions, pnpm.overrides."""
    data = json.loads(text) if text else {}
    return {k: json.dumps(data[k], sort_keys=True) for k in keys if isinstance(data, dict) and k in data}


def check_dependencies(path: str, old: str, new: str, rules: dict, by_name: bool = True) -> list[Finding]:
    """`by_name=False`: the catalogue judges the names, through the lock (0145); the form is still judged here."""
    allowed = {re.sub(r"[-_.]+", "-", n).lower() for n in rules["allowlist"]}
    found = []
    if matches(path, rules["opaque_manifests"]):
        return [finding("dependency-manifest-unchecked", path, "a manifest the rules cannot read; change it by hand")]
    try:
        if path.lower().endswith("package.json"):
            if _resolution_controls(old, rules["resolution_keys"]) != _resolution_controls(new, rules["resolution_keys"]):
                # An override can swap an allowed transitive package for another package, a URL or an install script.
                found.append(finding("dependency-resolution-control", path,
                                     f"changes {'/'.join(rules['resolution_keys'])}, which redirect what dependencies resolve to"))
            old_deps, old_scripts = _package_json(old) if old else ({}, {})
            new_deps, new_scripts = _package_json(new)
            if _resolution_controls(old, rules["module_resolution_keys"]) != _resolution_controls(new, rules["module_resolution_keys"]):
                # 0043: `imports`, `exports`, `type` and the like decide which file an import in this package loads.
                found.append(finding("module-resolution-control", path,
                                     f"changes one of {'/'.join(rules['module_resolution_keys'])}, which redirect module resolution"))
            for key in rules["install_script_keys"]:
                if key in new_scripts and new_scripts[key] != old_scripts.get(key):
                    found.append(finding("dependency-install-script", path, f"adds the install script {key!r}"))
            added = {n: s for n, s in new_deps.items() if n not in old_deps or old_deps[n] != s}
            odd = [s for s in added.values() if not re.fullmatch(r"[^@]+@[\^~<>=0-9.*xX |-]+", s)]
            names = {n: s for n, s in added.items() if s not in odd}
        else:
            if path.lower().endswith("pyproject.toml") and \
                    _tool_sections(old, rules["pyproject_tool_sections"]) != _tool_sections(new, rules["pyproject_tool_sections"]):
                # Poetry, uv, PDM and Hatch declare and redirect dependencies in their own tables; none is read here.
                found.append(finding("dependency-tool-section", path, "changes a tool-specific dependency table "
                                     f"({', '.join(rules['pyproject_tool_sections'])}), which these rules do not read"))
            parse = _pyproject_names if path.lower().endswith("pyproject.toml") else _requirement_names
            old_names, _ = parse(old) if old else ({}, [])
            new_names, odd = parse(new)
            names = {n: s for n, s in new_names.items() if old_names.get(n) != s}
            odd = [o for o in odd if o not in (parse(old)[1] if old else [])]
    except (ValueError, TypeError, KeyError, AttributeError, tomllib.TOMLDecodeError) as exc:
        # A manifest of the wrong shape (`project = "x"`, `"dependencies": []`) is refused, not a crash of the gate.
        return found + [finding("dependency-manifest-unreadable", path, f"cannot read the manifest: {exc!r}"[:300])]
    for spec in odd:
        found.append(finding("dependency-spec-not-plain", path, f"{spec!r} is a URL, a path, an option or not a plain name"))
    for name in names if by_name else ():
        if re.sub(r"[-_.]+", "-", name).lower() not in allowed:
            found.append(finding("dependency-not-allowed", path, f"{name} is not on the allowlist"))
    return found


def _judge_entry(entry: Entry, scratch: Scratch, scope: Scope, policy: Policy, rules: dict,
                 shadow: ShadowRules, by_name: bool = True) -> list[Finding]:
    problem = path_problem(entry.path)
    location = entry.path.decode("utf-8", "replace")
    if problem:
        return [finding(problem[0], location, f"the path is refused: {problem[1]}")]
    found = []
    modes = {entry.old_mode, entry.new_mode} - {MODE_NONE}
    if MODE_LINK in modes:
        found.append(finding("symlink", location, "a symbolic link is added, retargeted or removed"))
    if MODE_SUBMODULE in modes:
        found.append(finding("submodule", location, "a submodule entry"))
    if entry.status == "M" and entry.old_mode != entry.new_mode and not found:
        found.append(finding("mode-change", location, f"mode {entry.old_mode} to {entry.new_mode}"))
    if entry.status == "A" and entry.new_mode == MODE_EXEC:
        found.append(finding("executable-new-file", location, "a new file with the executable bit"))
    if entry.status != "D" and entry.new_mode not in (MODE_FILE, MODE_EXEC) and not found:
        found.append(finding("unsupported-mode", location, f"mode {entry.new_mode}"))
    if not matches(location, list(scope.allowed)):
        found.append(finding("out-of-scope", location, f"not covered by the scope of task {scope.task}"))
    classes = policy.classes_of(location)
    if entry.status != "D" and shadow.shadows(location):
        classes.add(CLASS_IMPORT_SHADOWING)
    locked = classes - policy.unlocked(scope.task_type)
    if locked:
        found.append(finding("protected-path", location, f"protected ({', '.join(sorted(locked))}) for a "
                                                         f"{scope.task_type} task"))
    if found or entry.status == "D":
        return found
    new = scratch.blob(entry.new_sha)
    if b"\0" in new[:8000]:
        found.append(finding("binary-file", location, "binary content"))
    elif len(new) > rules["size"]["max_file_bytes"]:
        found.append(finding("file-too-large", location, f"{len(new)} bytes"))
    elif matches(location, rules["dependencies"]["manifests"] + rules["dependencies"]["opaque_manifests"]):
        old = scratch.blob(entry.old_sha).decode("utf-8", "replace")
        found += check_dependencies(location, old, new.decode("utf-8", "replace"), rules["dependencies"], by_name)
    return found


def admit(candidate: Candidate, scope: Scope, policy: Policy, scratch: Scratch, keys: Keys,
          shadow: ShadowRules, lock_findings: list[Finding] | None = None, by_name: bool = True) -> GateResult:
    """`lock_findings` are what Z1 refused in the candidate tree's lock file before any fetch (0044)."""
    started = time.monotonic()
    rules = policy.data
    found = check_message(candidate.message, rules["commit_text"]) + list(lock_findings or [])
    details: dict = {"scope_sha256": scope.sha256(), "task_type": scope.task_type}

    def done(result: str) -> GateResult:
        return GateResult(GATE, result, keys, found, details, round(time.monotonic() - started, 4))

    size = rules["size"]
    if len(candidate.patch) > size["max_patch_bytes"]:
        found.append(finding("patch-too-large", "patch", f"{len(candidate.patch)} bytes, limit {size['max_patch_bytes']}"))
        return done(FAIL)
    if BINARY_PATCH.search(candidate.patch):
        found.append(finding("binary-patch", "patch", "a binary patch (its deltas can expand without bound)"))
        return done(FAIL)
    try:
        base_tree = scratch.tree_of(candidate.base)
        tree = scratch.apply(candidate.base, candidate.patch)
    except (gitutil.GitError, UnicodeError) as exc:
        found.append(finding("patch-does-not-apply", "patch", str(exc)[:300]))
        return done(FAIL)
    entries = scratch.entries(base_tree, tree)
    touched = sorted({e.path.decode("utf-8", "replace") for e in entries})
    details |= {"base_tree": base_tree, "tree": tree, "touched": touched}
    if not entries:
        found.append(finding("empty-change", "patch", "the patch changes nothing"))
        return done(FAIL)
    for entry in entries:
        found += _judge_entry(entry, scratch, scope, policy, rules, shadow, by_name)
    changed = sum(a + d for a, d in scratch.numstat(base_tree, tree).values())
    details["changed_lines"] = changed
    if len(entries) > size["max_files"] or changed > size["max_changed_lines"]:
        found.append(finding("diff-too-large", "patch", f"{len(entries)} files and {changed} changed lines, limits "
                                                         f"{size['max_files']} and {size['max_changed_lines']}"))
    for clash in sorted(_spellings(scratch.paths(tree)) - _spellings(scratch.paths(base_tree))):
        found.append(finding("path-case-collision", clash, "two spellings of one path on a case-insensitive file system"))
    return done(FAIL if found else PASS)
