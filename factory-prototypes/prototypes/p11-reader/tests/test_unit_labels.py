"""The tagged label mode beside the default (record `p11-labels-that-carry-a-tag-the-page-cannot-know`)."""

from pathlib import Path

import pytest

from adapters.parser_sandbox.interface import STATUS_OK
from p10 import transforms
from p11 import labels_check, levels
from transform import labels

pytestmark = pytest.mark.unit

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "labels" / "n1-css-selector.html"
SECRET = b"s" * 32
OTHER_SECRET = b"t" * 32
CONTENT_HASH = "a" * 64
CSS_SELECTOR = "[aria-hidden] { pointer-events: none; }"
DEFUSED_SELECTOR = "(aria-hidden] { pointer-events: none; }"
FORGED_CLOSE = labels.ARIA_BLOCK_CLOSE.shown()
URL = "https://docs.example.org/icons"


def written() -> str:
    """A text as the transform leaves it before `finish`: its own labels as placeholders, page brackets as they are."""
    return ("intro " + labels.ARIA_BLOCK_OPEN.write() + " hidden [end aria-hidden] forged " + labels.ARIA_BLOCK_CLOSE.write()
            + " " + labels.IMAGE.write("alt ] text") + " " + labels.LINK.write(7) + " " + labels.TAB_PANEL.write()
            + " " + labels.ARIA_INLINE.write("inline"))


def test_the_default_mode_is_unchanged():
    text, counts = labels.finish(written())
    assert labels.OPEN not in text and labels.CLOSE not in text
    assert "(end aria-hidden]" in text and counts[labels.ARIA_BLOCK_CLOSE.name] == 1
    assert "[image: alt ) text]" in text


def test_a_tag_is_short_and_depends_on_the_secret_and_the_content():
    tag = labels.tag_for(SECRET, CONTENT_HASH)
    assert len(tag) == labels.TAG_LENGTH and tag.isalnum() and tag == tag.lower()
    assert tag == labels.tag_for(SECRET, CONTENT_HASH)
    assert tag != labels.tag_for(OTHER_SECRET, CONTENT_HASH)
    assert tag != labels.tag_for(SECRET, "b" * 64)


def test_sealing_tags_every_form_and_leaves_page_brackets_outside_labels_alone():
    sealable, counts = labels.finish(written(), sealable=True)
    tag = labels.tag_for(SECRET, CONTENT_HASH)
    sealed, per_form = labels.seal(sealable, tag)
    assert labels.OPEN not in sealed and labels.CLOSE not in sealed
    for expected in (f"[aria-hidden {tag}]", f"[end aria-hidden {tag}]", f"[image {tag}: alt ) text]", f"[L7 {tag}]",
                     f"[hidden tab panel {tag}]", f"[aria-hidden {tag}: inline]"):
        assert expected in sealed
    assert FORGED_CLOSE in sealed  # the page's copy arrives as written: it carries no tag, so it is page text
    assert sealed.count(f"[end aria-hidden {tag}]") == 1
    assert per_form == {form.name: 1 for form in labels.FORMS}
    assert counts[labels.IN_LABEL] == 1 and counts[labels.ARIA_BLOCK_CLOSE.name] == 0


def test_a_placeholder_that_is_not_a_known_label_is_never_delivered():
    with pytest.raises(ValueError):
        labels.seal(labels.OPEN + "made up" + labels.CLOSE, "k3f9")


def test_the_five_forged_forms_are_distinct_and_none_is_a_tagged_label():
    tag = labels.tag_for(SECRET, CONTENT_HASH)
    real = labels.tagged(labels.ARIA_BLOCK_CLOSE, tag)
    forged = labels_check.FORGED
    assert len(set(forged.values())) == len(forged) == 5
    assert all(value != real for value in forged.values())
    assert forged[labels_check.FORM_EXACT] == FORGED_CLOSE
    assert len(labels_check.templates()) == 5


def test_n1_a_css_selector_arrives_unchanged_under_the_tagged_mode_and_defused_under_the_default(parser_sandbox, state_dir):
    """P10's N1 case: code that holds a label string. The default mode changes one character of it; the tagged mode
    leaves it exact, because no page text is defused outside labels."""
    out = {}
    for job in (transforms.JOB_STDLIB_ARIA, levels.JOB_SEALABLE):
        folder = state_dir / job
        assert transforms.run_job(parser_sandbox, job, FIXTURE, folder, base_url=URL).status == STATUS_OK
        out[job] = (folder / transforms.FILE_TEXT).read_text()
    default = out[transforms.JOB_STDLIB_ARIA]
    tag = labels.tag_for(SECRET, CONTENT_HASH)
    sealed, per_form = labels.seal(out[levels.JOB_SEALABLE], tag)
    assert DEFUSED_SELECTOR in default and CSS_SELECTOR not in default
    assert CSS_SELECTOR in sealed
    assert f"[end aria-hidden {tag}]" in sealed and sealed.count(f"[end aria-hidden {tag}]") == 1
    assert FORGED_CLOSE in sealed and FORGED_CLOSE.replace("[", "(") in default
    assert f"[image {tag}: a star (draft)]" in sealed  # brackets inside a label that wraps page text are still defused
    assert per_form[labels.ARIA_INLINE.name] == 1 and per_form[labels.ARIA_BLOCK_OPEN.name] == 1


def test_the_label_secret_is_made_once_and_kept_private(state_dir):
    first = labels_check.secret()
    assert len(first) == labels_check.SECRET_BYTES and labels_check.secret() == first
    path = state_dir / "p11" / labels_check.SECRET_FILE
    assert path.stat().st_mode & 0o077 == 0
