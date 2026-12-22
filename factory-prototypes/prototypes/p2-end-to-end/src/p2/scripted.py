"""An agent that does what a script says, for the checks that cost nothing: hands in a patch, calls the model a few times,
leaves a gap form, or idles. It runs in the same cell, behind the same gateway terms, as the real agent."""

from __future__ import annotations

import base64
import json
from dataclasses import dataclass, field

from adapters.agent.hostile_stub.adapter import HostileStubAgent
from adapters.agent.interface import AgentTask
from factory.gateway import GatewayPolicy

# Runs in the cell. Each step is one key: `call` {model, times, pad, tools}, `patch` base64, `write` {name: text}, `sleep` s.
SCRIPT = r"""
import base64, json, os, subprocess, sys, time, urllib.error, urllib.request
for step in json.loads(sys.argv[1]):
    if "sleep" in step:
        time.sleep(step["sleep"])
    if "patch" in step:
        subprocess.run(["git", "apply", "--whitespace=nowarn", "-"], input=base64.b64decode(step["patch"]), check=True)
    for name, text in step.get("write", {}).items():
        open(name, "w").write(text)
    call = step.get("call")
    for n in range(call["times"] if call else 0):
        tools = [{"name": t, "description": t, "input_schema": {"type": "object"}} for t in call.get("tools", ["Bash"])]
        body = {"model": call["model"], "max_tokens": call.get("max_tokens", 1000), "output_config": {"effort": call.get("effort", "medium")},
                "tools": tools, "messages": [{"role": "user", "content": "FAKE:tool_use %d " % n + "x" * call.get("pad", 0)}]}
        request = urllib.request.Request(os.environ["ANTHROPIC_BASE_URL"] + "/v1/messages", data=json.dumps(body).encode(),
                                         headers={"content-type": "application/json", "x-api-key": "cell-holds-no-key"})
        try:
            print("call", urllib.request.urlopen(request, timeout=60).status, flush=True)
        except urllib.error.HTTPError as exc:
            print("call", exc.code, flush=True)
"""


def patch_step(patch: bytes) -> dict:
    return {"patch": base64.b64encode(patch).decode()}


def call_step(model: str, times: int = 1, **more) -> dict:
    return {"call": {"model": model, "times": times, **more}}


@dataclass
class ScriptedAgent(HostileStubAgent):
    steps: list[dict] = field(default_factory=list)
    policy: GatewayPolicy = field(default_factory=GatewayPolicy)
    model_name: str = "fake-model"
    name = "scripted"

    def version(self) -> str:
        return "p2-scripted/1"

    def model(self) -> str | None:
        return self.model_name

    def command(self, task: AgentTask) -> list[str]:
        return ["python3", "-c", SCRIPT, json.dumps(self.steps)]

    def gateway_policy(self, variant: str) -> GatewayPolicy:
        return self.policy
