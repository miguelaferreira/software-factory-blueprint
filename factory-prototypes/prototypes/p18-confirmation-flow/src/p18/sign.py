"""Ask one presence key for one signature over one request, with the ledger around it (0068).

One signing at a time: a lock file in the state's folder. The intent is written to the ledger before the key is asked,
the outcome after, and the signature is checked by the verifier before it is committed. A confirmation that reaches the
state repository without that pair of entries is a health finding (`unrequested-signature`).
"""

from __future__ import annotations

import fcntl
import os
import time
from contextlib import contextmanager
from pathlib import Path

from adapters.presence.interface import PresenceKey, PresenceUnavailable
from factory import events as ev
from p18 import apply as ap, request as rq, sshsig, verifier

LOCK_NAME = "signing.lock"


class SigningBusy(RuntimeError):
    pass


@contextmanager
def one_at_a_time(folder: Path):
    """0068 point 2: a second `confirm` on this machine stops instead of queueing a second prompt behind the first."""
    folder.mkdir(parents=True, exist_ok=True)
    handle = os.open(folder / LOCK_NAME, os.O_CREAT | os.O_RDWR, 0o600)
    try:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise SigningBusy("another confirmation is being signed; one request, one prompt, one signature") from exc
        yield
    finally:
        os.close(handle)


def sign_request(flow: ap.Flow, key: PresenceKey, operator: str, request_hash: str, lock_dir: Path) -> dict:
    """One operator's signature over one request, recorded in the state. Returns the verifier's reading of it."""
    with one_at_a_time(lock_dir):
        state = flow.state()
        request = verifier.check_request(state.repo, state.tip, state.control, state.history, request_hash, int(time.time()))
        fingerprint = sshsig.fingerprint(sshsig.public_key(key.public_key())[1])
        flow.log(ev.KIND_CONFIRMATION_REQUESTED, request=request_hash, operator=operator, key=fingerprint,
                 last_counter=state.history.counters.get(fingerprint), provider=key.name)
        started = time.monotonic()
        try:
            signature = key.sign(rq.message(request, operator), sshsig.NAMESPACE)
            record = verifier.confirmation_record(request, operator, signature)
            found = verifier.check_confirmation(record, request, state.control, state.history.counters, operator)
        except (PresenceUnavailable, verifier.Refused) as exc:
            flow.log(ev.KIND_CONFIRMATION_FAILED, request=request_hash, operator=operator, key=fingerprint, reason=str(exc)[:300])
            raise
        flow.log(ev.KIND_CONFIRMATION_SIGNED, request=request_hash, operator=operator, key=fingerprint, flags=found["flags"],
                 counter=found["counter"], prompt_s=round(time.monotonic() - started, 3))
        ap.record_confirmation(flow, request_hash, operator, signature)
        return found
