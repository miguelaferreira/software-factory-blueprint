"""`confirm`: show one request, ask once, ask the key once (0093 point 1).

The operator reads `request.txt` as any git client would show it, sees the short code, and answers. For a weakening
request the answer is the number of weakenings the request lists, not `y`: the prompt does not print it (0105 point 6). Then one prompt, one touch, one signature, and the code again with the
commit that holds the confirmation, which is what a second device can show.
"""

from __future__ import annotations

import time
from pathlib import Path

from adapters.presence.interface import PresenceKey
from factory import events as ev
from p18 import apply as ap, canonical, differ, request as rq, sign, verifier

ASK_COUNT = "This request weakens the factory. Type the number of weakenings it lists to sign it, anything else to stop: "
EMERGENCY_WORD = "emergency"
ASK_EMERGENCY = f"This request skips the corpus replay. Type {EMERGENCY_WORD} to sign it, anything else to stop: "
ONE_TOUCH = ("One touch. A second prompt, or a prompt you did not ask for, is a security event: stop, reject, and report it.")


def confirm(flow: ap.Flow, key: PresenceKey, operator: str, request_hash: str, lock_dir: Path, *, ask=input, say=print) -> dict:
    """Returns {signed, code, opened_s (how long the operator had the request open), applied_ready}."""
    state = flow.state()
    request = verifier.check_request(state.repo, state.tip, state.control, state.history, request_hash, int(time.time()))
    code = canonical.short_code(request_hash)
    flow.log(ev.KIND_REQUEST_OPENED, request=request_hash, operator=operator, code=code)
    opened = time.monotonic()
    say(rq.render(request))
    weakenings = len(differ.weakening(request["core"]["diff"]))
    if weakenings:  # 0105 point 6: the answer is something the request says, and the prompt does not repeat it
        agreed = ask(ASK_COUNT).strip() == str(weakenings)
    elif request["envelope"]["mode"] == rq.MODE_EMERGENCY:
        agreed = ask(ASK_EMERGENCY).strip().lower() == EMERGENCY_WORD
    else:
        agreed = ask(f"Sign request {code}? [y/N] ").strip().lower() in ("y", "yes")
    waited = round(time.monotonic() - opened, 1)
    if not agreed:
        say(f"Not signed. `reject {code}` rejects it; it is rejected on its own when it expires.")
        return {"signed": False, "code": code, "opened_s": waited}
    say(ONE_TOUCH)
    found = sign.sign_request(flow, key, operator, request_hash, lock_dir)
    after = flow.state()
    have = len({c["operator"] for c in after.history.confirmations if c["request"] == request_hash})
    need = request["core"]["required_signatures"]
    say(f"Signed {code} as {operator} (flags 0x{found['flags']:02x}, counter {found['counter']}); the confirmation is commit "
        f"{after.tip[:12]} of the state repository. {have} of {need} signature(s).")
    return {"signed": True, "code": code, "opened_s": waited, "ready": have >= need, "flags": found["flags"], "counter": found["counter"]}
