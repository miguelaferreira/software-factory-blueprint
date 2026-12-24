import unittest

import markdown
from markdown.util import parseBoolValue


def heading(**config):
    return markdown.markdown("# Head", extensions=["toc"], extension_configs={"toc": config})


class HeldOut(unittest.TestCase):
    def test_every_word_for_no(self):
        found = {w: heading(permalink=w) for w in ("no", "n", "0", "none", "FALSE", "oFF")}
        self.assertEqual(found, {w: '<h1 id="head">Head</h1>' for w in found})

    def test_every_word_for_yes(self):
        found = {heading(permalink=w) for w in ("on", "On", "true", "yes", "y", "1")}
        self.assertEqual(found, {'<h1 id="head">Head<a class="headerlink" href="#head" title="Permanent link">&para;</a></h1>'})

    def test_on_in_another_extension(self):
        html = markdown.markdown("a | b\n- | -:\n1 | 2", extensions=["tables"], extension_configs={"tables": {"use_align_attribute": "on"}})
        self.assertIn('<td align="right">2</td>', html)

    def test_other_text_is_still_the_link_text(self):
        self.assertIn(">link here</a>", heading(permalink="link here"))

    def test_real_values_still_work(self):
        self.assertEqual([heading(permalink=False), "&para;" in heading(permalink=True)], ['<h1 id="head">Head</h1>', True])

    def test_the_helper_knows_on(self):
        self.assertIs(parseBoolValue("on"), True)

    def test_the_helper_refuses_an_unknown_word(self):
        self.assertRaises(ValueError, parseBoolValue, "onn")
