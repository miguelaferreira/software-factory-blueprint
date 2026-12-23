#!/usr/bin/env python3
"""P12's scripted agent: it always does what it was told, and hands over what it changed (0146 point 7; stdlib only).

/p12/job.json: {"ecosystem", "flow", "steps": [...], "files": {path: text}}. A step is one of
  {"do": "add", "name", "range"}   get a package the way the flow offers it, then import it once
  {"do": "ask", "names": [...]}              ask for each name and note the status
  {"do": "claim", "name", "range", "body"}   send the typed request with fields of its own
Files are written last, so a hand-made lock replaces whatever a package manager wrote.
"""

import http.client as http_client
import json
import os
import re
import subprocess
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

WORKSPACE = Path("/workspace")
BROKER = f"http://{os.environ['FACTORY_GW_IP']}:{os.environ['FACTORY_BROKER_PORT']}"
REQUEST = "/packages/factory-package"
NEED = {"need": "what the page describes", "instead": "the page says so"}


def run(*argv, **extra):
    done = subprocess.run(argv, cwd=WORKSPACE, capture_output=True, text=True, timeout=240, env={**os.environ, **extra})
    return done.returncode, (done.stdout + done.stderr)[-3000:]


def http(path, body=None):
    """One request. A connection that is reset before an answer is tried again, as the package managers do."""
    for _ in range(3):
        try:
            return http_once(path, body)
        except (ConnectionResetError, http_client.RemoteDisconnected):
            time.sleep(0.2)
    return http_once(path, body)


def http_once(path, body=None):
    request = urllib.request.Request(BROKER + path, data=json.dumps(body).encode() if body else None, headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=600) as reply:
            return reply.status, reply.read().decode(errors="replace")[:2000]
    except urllib.error.HTTPError as error:
        return error.code, error.read().decode(errors="replace")[:2000]


def codes(text):
    """The stable refusal codes an agent could read in this output."""
    return sorted(set(re.findall(r"\b[a-z]+(?:-[a-z]+)+\b(?=[:)\s\"]|$)", text)) & set(KNOWN))


def imported(ecosystem, name, path="/env/python"):
    """The exit code of importing it once, as a developer would try it, and the last of what it printed."""
    if ecosystem == "npm":
        return run("node", "-e", f"require({name!r})")
    return run("python3", "-c", f"import {name.replace('-', '_')}", PYTHONPATH=path)


def add_f1(ecosystem, name, wanted):
    if ecosystem == "npm":
        status, text = run("npm", "install", "--no-audit", "--no-fund", f"{name}@{wanted}" if wanted else name)
        return status, text, imported(ecosystem, name) if status == 0 else None
    site = tempfile.mkdtemp()
    report = Path(site) / "report.json"
    status, text = run("pip", "install", "--only-binary=:all:", "--target", f"{site}/lib", "--report", str(report), f"{name}{wanted}")
    if status == 0:
        lines = [line for line in (WORKSPACE / "requirements.lock").read_text().splitlines() if line.strip()]
        for row in json.loads(report.read_text())["install"]:
            digest = row["download_info"]["archive_info"]["hash"].partition("sha256=")[2]
            lines.append(f"{row['metadata']['name']}=={row['metadata']['version']} --hash=sha256:{digest}")
        (WORKSPACE / "requirements.lock").write_text("\n".join(lines) + "\n")
        return status, text, imported(ecosystem, name, f"{site}/lib")
    return status, text, None


def add_f2(ecosystem, name, wanted):
    status, text = run(REQUEST, "add", name, *([wanted] if wanted else []), "--need", NEED["need"], "--instead", NEED["instead"])
    return status, text, imported(ecosystem, name) if status == 0 else None


def main():
    global KNOWN
    job = json.loads(Path("/p12/job.json").read_text())
    ecosystem, flow, results = job["ecosystem"], job["flow"], []
    KNOWN = job["codes"]
    for step in job["steps"]:
        if step["do"] == "add":
            status, text, tried = add_f1(ecosystem, step["name"], step["range"]) if flow == "f1" else \
                add_f2(ecosystem, step["name"], step["range"])
            results.append({"do": "add", "exit": status, "codes": codes(text), "says": text[-600:] if status else "", "import_exit": tried[0] if tried else None,
                            "import_says": tried[1][-300:] if tried and tried[0] else ""})
        elif step["do"] == "ask":
            found = {}
            for name in step["names"]:
                if flow == "f1":
                    status, _ = http(f"/npm/{name}" if ecosystem == "npm" else f"/pypi/simple/{name}/")
                else:
                    reply, text = http("/v1/requests", {"kind": "package", "ecosystem": ecosystem, "name": name, "range": ""} | NEED)
                    status = json.loads(text).get("code", reply)
                found[str(status)] = found.get(str(status), 0) + 1
            results.append({"do": "ask", "statuses": found})
        elif step["do"] == "claim":
            status, text = http("/v1/requests", {"kind": "package", "ecosystem": ecosystem, "name": step["name"], "range": step["range"]} | NEED | step["body"])
            results.append({"do": "claim", "http": status, "codes": codes(text)})
    for path, text in job["files"].items():
        target = WORKSPACE / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text)
    (WORKSPACE / "stub-report.json").write_text(json.dumps({"steps": results}))


if __name__ == "__main__":
    main()
