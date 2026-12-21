"""The process that parses one hostile page (Z3 code; record `p10-transform-sandbox-sandbox-exec`).

    python -I -B worker.py <roots> <job> <input> <output folder> [<base url> [<charset> [<second input>]]]

It runs under the parser sandbox with no network, no writes outside its output folder and no reads of the operator's
files. `<roots>` is a `:`-separated list of import roots, because `-I` leaves the path empty. It writes `text` and
`meta.json` and exits 0, or exits non-zero and writes nothing useful. It prints nothing about the page.
"""

from __future__ import annotations

import json
import sys

JOB_RETENTION = "retention"
JOB_EMPTY = "empty"  # starts the interpreter and exits: the cost of an empty worker (M6)
EXIT_USAGE = 64
EXIT_UNKNOWN_JOB = 65


def adapters() -> dict:
    """Job name -> a function that builds the adapter. Imports happen only for the job asked for."""
    def stdlib(**kwargs):
        from adapters.html_text.inert_stdlib.adapter import InertStdlib
        return InertStdlib(**kwargs)

    def trafilatura(**kwargs):
        from adapters.html_text.inert_trafilatura.adapter import InertTrafilatura
        return InertTrafilatura(**kwargs)

    def markdownify():
        from adapters.html_text.markdown_markdownify.adapter import MarkdownMarkdownify
        return MarkdownMarkdownify()

    def dump(reasons: bool = False):
        from adapters.html_text.text_dump.adapter import TextDump
        return TextDump(reasons=reasons)

    def js_signal():
        from adapters.html_text.js_signal.adapter import JsSignal
        return JsSignal()

    return {
        "inert-stdlib": lambda: stdlib(),
        "inert-stdlib-tabs": lambda: stdlib(keep_hidden_tabpanels=True),
        "inert-stdlib-main": lambda: stdlib(main_only=True),
        "inert-stdlib-aria": lambda: stdlib(label_aria_hidden=True),
        "inert-stdlib-aria-sealable": lambda: stdlib(label_aria_hidden=True, sealable_labels=True),
        "inert-trafilatura": lambda: trafilatura(),
        "inert-trafilatura-raw": lambda: trafilatura(raw=True),
        "markdown-markdownify": markdownify,
        "text-dump": lambda: dump(),
        "text-dump-reasons": lambda: dump(reasons=True),
        "js-signal": js_signal,
    }


def main(argv: list[str]) -> int:
    if len(argv) < 5:
        return EXIT_USAGE
    roots, job, source, out = argv[1:5]
    base_url = argv[5] if len(argv) > 5 else ""
    charset = argv[6] if len(argv) > 6 else ""
    sys.path[:0] = [r for r in roots.split(":") if r]
    from transform.quiet import no_kernel_settings
    no_kernel_settings()  # before any transform is imported
    with open(source, "rb") as f:
        raw = f.read()
    if job == JOB_RETENTION:
        from transform import htmltree
        from transform.retention import retention
        with open(argv[7], encoding="utf-8", errors="replace") as f:
            delivered = f.read()
        text, meta = "", retention(htmltree.decode(raw, charset), delivered)
    elif job == JOB_EMPTY:
        text, meta = "", {}
    elif job not in adapters():
        return EXIT_UNKNOWN_JOB
    else:
        adapter = adapters()[job]()
        result = adapter.transform(raw, base_url, charset)
        text, meta = result.text, dict(result.meta)
        meta["transform"] = adapter.name
        meta["transform_version"] = adapter.version
    with open(f"{out}/text", "w", encoding="utf-8", errors="replace") as f:
        f.write(text)
    with open(f"{out}/meta.json", "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=True)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
