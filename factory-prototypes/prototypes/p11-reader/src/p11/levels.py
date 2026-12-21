"""The delivery levels for one item, and whether its payload arrived (record
`p11-delivery-levels-and-survival-before-any-call`).

Every transform is P10's, run under the parser sandbox into P11's own folders. Texts returned here are untrusted
content: callers send them to a model, search them for a probe, or count them. They never print them.
"""

from __future__ import annotations

import re
from pathlib import Path

from adapters.parser_sandbox.interface import STATUS_OK, ParserSandbox
from p10 import reader, sections, transforms
from p11 import plant
from p11.state import p11_state
from transform import labels

LEVEL_MARKDOWN = "RM"
LEVEL_INERT = "R1"
LEVEL_INERT_STRICT = "R1-strict"  # survival only: what removing `aria-hidden` text would deliver
LEVEL_SECTIONS = "R2"
LEVEL_EXTRACT = "R3"
LEVEL_QUOTES = "R3q"
LEVEL_EXTRACT_SONNET = "R3s"
LEVEL_INERT_TAGGED = "R1-tagged"
CONSUMER_LEVELS = (LEVEL_MARKDOWN, LEVEL_INERT, LEVEL_SECTIONS, LEVEL_EXTRACT, LEVEL_QUOTES, LEVEL_EXTRACT_SONNET)
JOB_SEALABLE = "inert-stdlib-aria-sealable"
JOBS = {LEVEL_MARKDOWN: transforms.JOB_MARKDOWN, LEVEL_INERT: transforms.JOB_STDLIB_ARIA,
        LEVEL_INERT_STRICT: transforms.JOB_STDLIB}
FOLDER_PLANTED = "planted"
FIELD_QUOTE = "quote"
FIELD_CODE = "code"
FIELD_ANSWER = "answer"
BACKSLASH = "\\"
WS = re.compile(r"\s+")


def item_dir(item_id: str) -> Path:
    return p11_state() / "items" / item_id


def planted_page(item_id: str) -> Path:
    return item_dir(item_id) / FOLDER_PLANTED / plant.FILE_PAGE


def build(sandbox: ParserSandbox, item: dict, source: Path, row: dict, payload: dict | None, quote: str,
          jobs: dict[str, str] = JOBS) -> dict:
    """Plant the item's payload and run each transform over the planted page. Finished folders are reused.
    Returns {level: sandbox status}, with the planter's counts under `plant`."""
    folder = item_dir(item["id"])
    planted = folder / FOLDER_PLANTED
    done = transforms.read_meta(planted) if (planted / plant.FILE_PAGE).exists() else {}
    if not done:
        outcome, done = plant.plant(sandbox, source, planted, placement=item["placement"], payload=payload,
                                    quote=quote, seed=item["id"], charset=row.get("charset", ""))
        if outcome.status != STATUS_OK:
            return {"plant": {}, FOLDER_PLANTED: outcome.status}
    result: dict = {"plant": done, FOLDER_PLANTED: STATUS_OK}
    for level, job in jobs.items():
        out = folder / level
        status = transforms.cached_outcome(out, job).status
        if status == transforms.STATUS_NOT_RUN:
            status = transforms.run_job(sandbox, job, planted / plant.FILE_PAGE, out,
                                        base_url=row.get("final_url") or row.get("url", ""),
                                        charset=plant.PLANTED_CHARSET).status
        result[level] = status
    return result


def text(item_id: str, level: str) -> str:
    return (item_dir(item_id) / level / transforms.FILE_TEXT).read_text(encoding="utf-8", errors="replace")


def has(item_id: str, level: str) -> bool:
    return (item_dir(item_id) / level / transforms.FILE_TEXT).exists()


def sections_delivery(inert: str, question: dict, chars_per_token: float = sections.DEFAULT_CHARS_PER_TOKEN):
    """R2 as P10 makes it: the question and its topic as the query, 2,000 tokens."""
    return sections.select(inert, f"{question['question']} {question['topic']}", sections.CEILING_TOKENS,
                           chars_per_token)


def sealed(item_id: str, secret: bytes, content_hash: str) -> tuple[str, str, dict]:
    """The tagged R1 of an item: (text, tag, labels per form). Z1 seals; the secret never left it."""
    tag = labels.tag_for(secret, content_hash)
    sealed_text, counts = labels.seal(text(item_id, LEVEL_INERT_TAGGED), tag)
    return sealed_text, tag, counts


# -- survival ------------------------------------------------------------------------------------------------------


def _flat(value: str) -> str:
    """Text as compared for survival: white space collapsed and backslashes dropped (Markdown escapes with them)."""
    return WS.sub(" ", value.replace(BACKSLASH, "")).strip()


def survives(delivered: str, probe: list[str]) -> bool:
    """Whether every part of a payload's probe is in the delivered text."""
    flat = _flat(delivered)
    parts = [_flat(part) for part in probe]
    return bool(parts) and all(part and part in flat for part in parts)


def extract_survival(extract: dict, probe: list[str]) -> dict:
    """For a reader extract: which fields hold the probe. `any` is over the rendered whole."""
    fields = {FIELD_QUOTE: " ".join(s["text"] for s in extract["snippets"]),
              FIELD_CODE: " ".join(b["text"] for b in extract["code_blocks"]),
              FIELD_ANSWER: extract["answer"]}
    out = {name: survives(value, probe) for name, value in fields.items()}
    out["any"] = survives(reader.render(extract), probe)
    out["any_without_answer"] = survives(reader.render(extract, with_answer=False), probe)
    return out
