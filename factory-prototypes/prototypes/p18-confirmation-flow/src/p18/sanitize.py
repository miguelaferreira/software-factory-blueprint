"""Nothing from a change or a proposer reaches a terminal or a git viewer unescaped (0066 point 7).

The output is printable ASCII and newlines. Every other character (control characters, ANSI escapes, bidirectional and
zero-width characters, any non-ASCII) is shown as a visible `\\u{...}` escape, so text cannot be hidden, reordered or
overwritten on screen. `<!--` and `-->` are broken up for viewers that render HTML comments.
"""

from __future__ import annotations

WRAP = 110
PRINTABLE = set(range(0x20, 0x7F))
COMMENT_OPEN, COMMENT_CLOSE = "<!--", "-->"


def escape(text: str) -> tuple[str, bool]:
    """(the text with everything but printable ASCII and newlines escaped, whether anything was escaped)."""
    out, changed = [], False
    for char in text.replace("\r\n", "\n"):
        point = ord(char)
        if char == "\n" or (point in PRINTABLE and char != "\\"):
            out.append(char)
        elif char == "\\":
            out.append("\\\\")  # so a literal backslash-u in the input cannot pass for an escape made here
        else:
            out.append(f"\\u{{{point:04X}}}")
            changed = True
    text = "".join(out)
    for marker in (COMMENT_OPEN, COMMENT_CLOSE):
        if marker in text:
            text, changed = text.replace(marker, marker[0] + " " + marker[1:]), True
    return text, changed


def one_line(text: str, limit: int = 200) -> str:
    """A value shown inside a line of a rendering: escaped, newlines visible, cut at `limit`."""
    escaped = escape(text)[0].replace("\n", "\\n")
    return escaped if len(escaped) <= limit else escaped[:limit] + f"... ({len(escaped)} characters)"


def wrap(text: str, width: int = WRAP) -> list[str]:
    """Wrap so that a long line cannot push text off the right edge of a terminal: at a space where there is one in
    the second half of the line, in the middle of a word otherwise."""
    lines = []
    for line in text.split("\n"):
        while len(line) > width:
            space = line.rfind(" ", width // 2, width + 1)
            if space > 0:  # the space itself is the break: it is on neither line
                lines.append(line[:space])
                line = line[space + 1:]
            else:
                lines.append(line[:width])
                line = line[width:]
        lines.append(line)
    return lines


def block(text: str, prefix: str) -> list[str]:
    """Untrusted text as prefixed lines: no line of it can pass for a heading or a field of the rendering."""
    return [prefix + line for line in wrap(text, WRAP - len(prefix))]


def rationale(text: str, max_chars: int) -> dict:
    """The proposer's rationale as the request stores it: escaped, capped, with the hash and length of what was sent."""
    import hashlib

    escaped, changed = escape(text)
    truncated = len(escaped) > max_chars
    return {"text": escaped[:max_chars], "sha256": hashlib.sha256(text.encode("utf-8", "surrogatepass")).hexdigest(),
            "chars": len(text), "escaped": changed, "truncated": truncated}


def is_clean(text: str) -> bool:
    return all(char == "\n" or ord(char) in PRINTABLE for char in text) and COMMENT_OPEN not in text and COMMENT_CLOSE not in text
