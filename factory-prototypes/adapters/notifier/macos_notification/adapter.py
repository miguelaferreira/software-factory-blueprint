"""An OS notification on macOS, through the system's own scripting tool (docs/decisions/0113). Nothing is installed.

The notification shows the notice's text and nothing else: no button, no link, no sound that differs by kind. macOS
attributes it to the scripting tool (Script Editor), which is where the operator grants permission, once.
"""

from __future__ import annotations

import json
import subprocess

from adapters.notifier.interface import Notice

OSASCRIPT = "/usr/bin/osascript"
TITLE = "Software factory"
TIMEOUT_S = 10
REQUIREMENTS = (
    "a way to show a short text to the logged-in user from a process in their session, with no third-party install",
    "no action attached to the notification: clicking it must not run, open or sign anything of the factory's",
)


def script(notice: Notice) -> str:
    """The AppleScript line. Both strings are JSON-quoted, which AppleScript reads as string literals for this alphabet."""
    return f"display notification {json.dumps(notice.text())} with title {json.dumps(TITLE)}"


class MacOsNotification:
    name = "macos-notification"
    requirements = REQUIREMENTS

    def __init__(self, run=subprocess.run):
        self._run = run

    def send(self, notice: Notice) -> bool:
        try:
            proc = self._run([OSASCRIPT, "-e", script(notice)], capture_output=True, timeout=TIMEOUT_S, stdin=subprocess.DEVNULL)
        except (OSError, subprocess.TimeoutExpired):
            return False
        return proc.returncode == 0
