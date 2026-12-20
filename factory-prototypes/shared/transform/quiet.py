"""What a sandboxed process does first, so that it needs nothing from the kernel's settings (Z3 code, stdlib only).

Importing `ctypes` (which the third-party transforms do) calls `os.uname()`, and that reads five kernel settings,
the host name among them. The sandbox denies all of them. A fixed answer keeps the imports working without telling
a parser the machine's name (record `p10-deny-by-default-parser-sandbox`, point 2).
"""

from __future__ import annotations

import os

FIXED_UNAME = ("Darwin", "sandbox", "24.0.0", "Darwin Kernel Version 24.0.0", "arm64")


def no_kernel_settings() -> None:
    fixed = os.uname_result(FIXED_UNAME)
    os.uname = lambda: fixed
