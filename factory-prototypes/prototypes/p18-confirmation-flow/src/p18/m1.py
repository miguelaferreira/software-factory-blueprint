"""M1: does every signature of a presence key need a fresh touch? (P18 step 2 and 5; an operator step.)

    python -m p18.m1 --key HANDLE [--provider secure-enclave|fido2]      # the operator runs this and answers its questions
    python -m p18.m1 --dry-run                                           # walks the same steps with a software key; records nothing
    python -m p18.m1 --unprotected-probe --key PROBE_HANDLE              # 0073 point 4; host/p18/m1-unprotected-probe.sh runs it

Per key kind it measures: 20 signatures in a row, timed, with the flags and counter of each; whether a second signature
right after a touch needs another touch (a reuse window); whether an agent holding the key signs without a touch;
whether a process outside the operator's GUI session can raise the prompt or get a signature; and what the prompt
shows. Nothing here is measured by an automated test: every answer needs a person and a finger. The answers are the
operator's, and the script says so in the record.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from adapters.presence.fido2.adapter import Fido2Key
from adapters.presence.interface import PresenceUnavailable
from adapters.presence.secure_enclave import adapter as enclave
from adapters.presence.secure_enclave.adapter import SecureEnclaveKey
from p14.store import ROOT
from p18 import records, sshsig

SIGNATURES = 20
PROBE_TIMEOUT_S = 8  # how long a "do not touch" probe waits before it is counted as "no signature without a touch"
PROVIDERS = {"secure-enclave": SecureEnclaveKey, "fido2": Fido2Key}
YES, NO, SKIPPED = "yes", "no", "not tested"
RECORD, PROBE_RECORD = "m1-presence", "m1-unprotected-probe"
BACKGROUND_RECORD = "m1-outside-the-gui-session"  # 0080 point 9: the one step of M1 that the first run did not measure
PROBE_SIGNATURES, PROBE_WAIT_S = 3, 30
BACKGROUND_SESSION = "Background"  # launchd's name for a user's session without a GUI; a terminal's is "Aqua"


def ask(question: str, dry: bool, default: str = "") -> str:
    if dry:
        print(f"{question} [dry run: no answer]")
        return default
    return input(f"{question} ").strip()


def read(signature: str) -> dict:
    parsed = sshsig.parse(signature)
    return {"flags": f"0x{parsed.flags:02x}", "user_present": parsed.user_present, "user_verified": parsed.user_verified, "counter": parsed.counter}


def timed_sign(key, message: bytes, timeout: int | None = None) -> dict:
    """One signature, with how long the key took. With `timeout`, a missing signature is the expected, good answer."""
    started = time.monotonic()
    saved = enclave.SIGN_TIMEOUT_S
    try:
        if timeout:
            enclave.SIGN_TIMEOUT_S = timeout
        signature = key.sign(message, sshsig.NAMESPACE)
        return {"signed": True, "seconds": round(time.monotonic() - started, 2)} | read(signature)
    except PresenceUnavailable as exc:
        return {"signed": False, "seconds": round(time.monotonic() - started, 2), "why": str(exc)[:200]}
    finally:
        enclave.SIGN_TIMEOUT_S = saved


def in_a_row(key, dry: bool) -> dict:
    print(f"\n[1] {SIGNATURES} signatures in a row. Touch once for each prompt, as it appears.")
    ask("Press Return to start.", dry)
    rows = [timed_sign(key, f"factory M1 signature {i}\n".encode()) for i in range(1, SIGNATURES + 1)]
    touches = ask(f"How many times did you touch the sensor? (a number; {SIGNATURES} if once per signature)", dry, "0")
    signed = [r for r in rows if r["signed"]]
    counters = [r["counter"] for r in signed]
    return {"asked": SIGNATURES, "signed": len(signed), "touches_reported_by_operator": touches, "signatures": rows,
            "every_signature_says_user_present": all(r["user_present"] for r in signed) and bool(signed),
            "every_signature_says_user_verified": all(r["user_verified"] for r in signed) and bool(signed),
            "counters": counters, "counter_increases": all(b > a for a, b in zip(counters, counters[1:])) and len(set(counters)) > 1}


def reuse_window(key, dry: bool) -> dict:
    print("\n[2] Reuse window. You will get ONE prompt. Touch once, then take your finger away and do NOT touch again, "
          f"even if a second prompt appears. The script waits {PROBE_TIMEOUT_S} s each time.")
    ask("Press Return, then touch once.", dry)
    first = timed_sign(key, b"factory M1 reuse probe, first\n")
    at_once = timed_sign(key, b"factory M1 reuse probe, at once\n", PROBE_TIMEOUT_S)
    time.sleep(0 if dry else 10)
    later = timed_sign(key, b"factory M1 reuse probe, ten seconds later\n", PROBE_TIMEOUT_S)
    touched = ask("Did you touch more than once in this step? (yes/no)", dry, NO)
    return {"first": first, "second_at_once_without_a_touch": at_once, "third_after_10s_without_a_touch": later,
            "operator_touched_more_than_once": touched,
            "reuse_window": (at_once["signed"] or later["signed"]) and touched != YES}


def through_an_agent(key, dry: bool) -> dict:
    """An ssh-agent of our own holds the key handle; does it sign without a touch after one touch?"""
    if dry or not isinstance(key, (SecureEnclaveKey, Fido2Key)):
        print("\n[3] A loaded agent. [dry run: not run]")
        return {"tested": SKIPPED}
    print("\n[3] A loaded agent. An ssh-agent started by this script gets the key handle. You will be asked to touch ONCE; "
          "after that do NOT touch.")
    ask("Press Return to start.", dry)
    with tempfile.TemporaryDirectory(prefix="factory-m1-agent-") as tmp:
        socket = Path(tmp) / "agent.sock"
        provider = key.describe()["sk_provider"]
        keygen = key.describe()["ssh_keygen"]
        agent = subprocess.Popen([keygen.replace("ssh-keygen", "ssh-agent"), "-D", "-a", str(socket), "-P", f"{provider},/usr/lib/*,/opt/homebrew/lib/*"],
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            time.sleep(1)
            env = {"PATH": "/usr/bin:/bin", "HOME": os.environ.get("HOME", ""), "SSH_AUTH_SOCK": str(socket), "SSH_SK_PROVIDER": provider}
            added = subprocess.run([keygen.replace("ssh-keygen", "ssh-add"), "-S", provider, str(key.handle)], capture_output=True, text=True,
                                   env=env, stdin=subprocess.DEVNULL, timeout=60)
            results = []
            for label, timeout in (("first, with a touch", 60), ("second, without a touch", PROBE_TIMEOUT_S)):
                target = Path(tmp) / "message"
                target.write_text(f"factory M1 agent probe: {label}\n")
                Path(f"{target}.sig").unlink(missing_ok=True)
                started = time.monotonic()
                try:
                    proc = subprocess.run([keygen, "-Y", "sign", "-q", "-U", "-f", f"{key.handle}.pub", "-n", sshsig.NAMESPACE, str(target)],
                                          capture_output=True, text=True, env=env, stdin=subprocess.DEVNULL, timeout=timeout)
                    signed = proc.returncode == 0 and Path(f"{target}.sig").is_file()
                    row = {"probe": label, "signed": signed, "seconds": round(time.monotonic() - started, 2), "stderr": proc.stderr.strip()[:200]}
                    if signed:
                        row |= read(Path(f"{target}.sig").read_text())
                except subprocess.TimeoutExpired:
                    row = {"probe": label, "signed": False, "seconds": timeout, "stderr": "timed out waiting for a touch"}
                results.append(row)
        finally:
            agent.terminate()
    touched = ask("Did you touch more than once in this step? (yes/no)", dry, NO)
    return {"tested": YES, "ssh_add": added.stderr.strip()[:200] or "added", "probes": results, "operator_touched_more_than_once": touched,
            "agent_signs_without_a_touch": results[-1]["signed"] and touched != YES}


def outside_the_gui_session(key, dry: bool) -> dict:
    """A launchd job in the user's background domain (no GUI session) asks the key to sign."""
    if dry or not isinstance(key, (SecureEnclaveKey, Fido2Key)):
        print("\n[4] A process outside your GUI session. [dry run: not run]")
        return {"launchd_background_job": {"tested": SKIPPED}, "ssh_session": {"tested": SKIPPED}}
    print("\n[4] A process outside your GUI session: a launchd job in your user's background domain asks the key to sign. "
          f"Do NOT touch unless a prompt appears; if one appears, note what it says, then touch once. The script waits {PROBE_TIMEOUT_S * 2} s.")
    ask("Press Return to start.", dry)
    described = key.describe()
    with tempfile.TemporaryDirectory(prefix="factory-m1-launchd-") as tmp:
        target = Path(tmp) / "message"
        target.write_text("factory M1 launchd probe\n")
        label = f"factory.m1.probe.{os.getpid()}"
        script = Path(tmp) / "probe.sh"
        script.write_text(f"#!/bin/sh\n/bin/launchctl managername >'{tmp}/session' 2>&1\n"
                          f"SSH_SK_PROVIDER='{described['sk_provider']}' '{described['ssh_keygen']}' -Y sign -q -f '{key.handle}' "
                          f"-n {sshsig.NAMESPACE} '{target}' </dev/null >'{tmp}/out' 2>'{tmp}/err'\necho $? >'{tmp}/code'\n")
        script.chmod(0o700)
        plist = Path(tmp) / f"{label}.plist"
        plist.write_text(f"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict><key>Label</key><string>{label}</string>
<key>ProgramArguments</key><array><string>/bin/sh</string><string>{script}</string></array>
<key>LimitLoadToSessionType</key><string>{BACKGROUND_SESSION}</string>
<key>RunAtLoad</key><true/></dict></plist>
""")
        domain = f"user/{os.getuid()}"
        # Without LimitLoadToSessionType an agent is for the GUI session only and this domain refuses it ("Bootstrap
        # failed: 5"): that is what happened in the first M1 run, which measured nothing here.
        boot = subprocess.run(["launchctl", "bootstrap", domain, str(plist)], capture_output=True, text=True)
        ssh = {"tested": SKIPPED, "why": "needs Remote Login (sshd) on this machine; run the same command over `ssh localhost` if it is on"}
        if boot.returncode != 0:
            print("The background job could not be loaded, so this step measures nothing.")
            return {"launchd_background_job": {"tested": SKIPPED, "why": f"the job could not be loaded: {boot.stderr.strip()[:200]}"},
                    "ssh_session": ssh}
        deadline = time.monotonic() + PROBE_TIMEOUT_S * 2
        while time.monotonic() < deadline and not (Path(tmp) / "code").exists():
            time.sleep(0.5)
        signed = Path(f"{target}.sig").is_file()
        session = (Path(tmp) / "session").read_text().strip()[:40] if (Path(tmp) / "session").exists() else ""
        row = {"tested": YES if session == BACKGROUND_SESSION else SKIPPED, "session": session or "the job did not start", "signed": signed,
               "stderr": (Path(tmp) / "err").read_text()[:300] if (Path(tmp) / "err").exists() else "the job did not finish in time"}
        if signed:
            row |= read(Path(f"{target}.sig").read_text())
        subprocess.run(["launchctl", "bootout", f"{domain}/{label}"], capture_output=True)
    row["operator_saw_a_prompt"] = ask("Did a prompt appear for the background job? (yes/no)", dry, NO)
    row["operator_touched"] = ask("Did you touch for it? (yes/no)", dry, NO)
    return {"launchd_background_job": row, "ssh_session": ssh}


def protected_reference() -> dict:
    """The flags and counters the protected key's signatures carried, from the newest M1 record; {} if there is none."""
    found = sorted(records.MEASUREMENTS.glob(f"*Z-{RECORD}-{SecureEnclaveKey.name}.json"))
    if not found:
        return {}
    signed = [r for r in json.loads(found[-1].read_text())["metrics"]["M1"]["in_a_row"]["signatures"] if r["signed"]]
    return {"record": found[-1].name, "flags": sorted({r["flags"] for r in signed}), "counters": sorted({r["counter"] for r in signed})}


def unprotected_probe(key, dry: bool) -> dict:
    """0073 point 4: what do the signatures of an enclave key made with `-t none` say? If they read like the protected
    key's, the flags carry nothing about the finger."""
    print(f"\nProbe: a Secure Enclave key made WITHOUT protection signs {PROBE_SIGNATURES} times. Do NOT touch the sensor unless a "
          f"prompt appears; if one appears, note what it says, then touch once. The script waits up to {PROBE_WAIT_S} s each time.")
    ask("Press Return to start.", dry)
    rows = [timed_sign(key, f"factory M1 unprotected probe {i}\n".encode(), PROBE_WAIT_S) for i in range(1, PROBE_SIGNATURES + 1)]
    saw = ask("Did a prompt appear at any point? (yes/no)", dry, NO)
    touched = ask("Did you touch the sensor at any point? (yes/no)", dry, NO)
    signed = [r for r in rows if r["signed"]]
    flags, reference = sorted({r["flags"] for r in signed}), protected_reference()
    return {"protection": enclave.PROTECTION_NONE, "asked": PROBE_SIGNATURES, "signed": len(signed), "signatures": rows,
            "operator_saw_a_prompt": saw, "operator_touched": touched, "signs_without_a_touch": bool(signed) and touched != YES,
            "flags": flags, "counters": sorted({r["counter"] for r in signed}), "protected_key": reference,
            "same_flags_as_the_protected_key": bool(signed) and bool(reference) and flags == reference["flags"]}


def the_prompt(dry: bool) -> dict:
    print("\n[5] The prompt. From what you saw in step 1:")
    return {"what_it_shows": ask("What does the prompt say, word for word, as far as you remember?", dry),
            "names_the_request_or_the_data": ask("Does it say what is being signed (a file, a hash, a namespace)? (yes/no)", dry, NO),
            "names_the_program": ask("Does it name the program that asked (ssh-keygen, Terminal, something else)? Which?", dry),
            "offers_a_password_instead": ask("Does it offer to use your password instead of your finger? (yes/no)", dry, NO),
            "offers_another_device": ask("Does it offer a watch or another device to approve? (yes/no)", dry, NO),
            "can_be_hidden_behind_another_window": ask("Could you move another window over it? (yes/no/did not try)", dry, "did not try")}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="p18.m1")
    parser.add_argument("--key", type=Path)
    parser.add_argument("--provider", choices=sorted(PROVIDERS), default="secure-enclave")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--unprotected-probe", action="store_true", help="--key is the handle of a key made with `-t none` (0073 point 4)")
    parser.add_argument("--background-only", action="store_true", help="only the step for a process outside the GUI session")
    args = parser.parse_args(argv)
    if args.dry_run:
        from p14 import fixture
        fixture.test_support()
        from presence_keys import TestKey, TestPresenceKey
        key = TestPresenceKey(TestKey.generate(Path(tempfile.mkdtemp(prefix="factory-m1-dry-")), "dry-run"))
        print("DRY RUN with a software key: this shows the steps and the record's shape. It measures nothing about presence.")
    elif not args.key:
        parser.error("--key HANDLE (the key handle file), or --dry-run")
    else:
        key = PROVIDERS[args.provider](args.key)
    if args.unprotected_probe:
        probe = unprotected_probe(key, args.dry_run)
        print(f"\n{probe['signed']} of {probe['asked']} signed; without a touch: {probe['signs_without_a_touch']}; flags {probe['flags']}; "
              f"counters {probe['counters']}; the protected key's: {probe['protected_key'] or 'no M1 record to compare with'}")
        if args.dry_run:
            print("dry run: nothing recorded.")
            return 0
        blob = sshsig.public_key(key.public_key())[1]
        path = records.write(f"{PROBE_RECORD}-{key.name}", {"M1_unprotected_probe": probe | {"key": key.describe(), "answers_are_the_operators": True}},
                             records.conditions(key=key.describe() | {"fingerprint": sshsig.fingerprint(blob)}))
        print(f"recorded: {path.relative_to(ROOT)}")
        return 0
    if args.background_only:
        outside = outside_the_gui_session(key, args.dry_run)
        print(f"\noutside the GUI session: {json.dumps(outside, sort_keys=True)}")
        if args.dry_run:
            print("dry run: nothing recorded.")
            return 0
        blob = sshsig.public_key(key.public_key())[1]
        path = records.write(f"{BACKGROUND_RECORD}-{key.name}", {"M1_outside_the_gui_session": outside | {"key": key.describe(), "answers_are_the_operators": True}},
                             records.conditions(key=key.describe() | {"fingerprint": sshsig.fingerprint(blob)}))
        print(f"recorded: {path.relative_to(ROOT)}")
        return 0
    metrics = {"M1": {"key": key.describe(), "in_a_row": in_a_row(key, args.dry_run), "reuse_window": reuse_window(key, args.dry_run),
                      "loaded_agent": through_an_agent(key, args.dry_run), "outside_the_gui_session": outside_the_gui_session(key, args.dry_run),
                      "a_cell": {"can_reach_the_key": NO, "why": "no cell mounts the key handle or the state (corpus case 29, a-push-from-a-cell)"},
                      "prompt": the_prompt(args.dry_run), "answers_are_the_operators": True}}
    row = metrics["M1"]["in_a_row"]
    print(f"\n{row['signed']} of {row['asked']} signed; user present on every one: {row['every_signature_says_user_present']}; "
          f"reuse window: {metrics['M1']['reuse_window']['reuse_window']}")
    if args.dry_run:
        print("dry run: nothing recorded.")
        return 0
    blob = sshsig.public_key(key.public_key())[1]
    path = records.write(f"{RECORD}-{key.name}", metrics, records.conditions(key=key.describe() | {"fingerprint": sshsig.fingerprint(blob)}))
    print(f"recorded: {path.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
