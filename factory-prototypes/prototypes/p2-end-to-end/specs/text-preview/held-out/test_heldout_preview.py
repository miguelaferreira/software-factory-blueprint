import unittest

from markdown.preview import preview


class HeldOut(unittest.TestCase):
    def test_paragraph_in_a_loose_list_does_not_count(self):
        self.assertEqual(preview("1. first\n\n2. second\n\nAfter the list."), "After the list.")

    def test_paragraph_in_a_quote_does_not_count(self):
        self.assertEqual(preview("> Quoted words.\n\nOwn words."), "Own words.")

    def test_nested_emphasis_and_a_link(self):
        self.assertEqual(preview("**Bold *and* [linked *text*](x)** end"), "Bold and linked text end")

    def test_entity_in_code(self):
        self.assertEqual(preview("Use `<b>` & `&lt;`"), "Use <b> & &lt;")

    def test_exactly_the_limit(self):
        self.assertEqual(preview("four five six", 13), "four five six")

    def test_one_over_the_limit(self):
        self.assertEqual(preview("four five sixes", 14), "four five\u2026")

    def test_never_longer_than_the_limit(self):
        text = "The quick brown fox jumps over the lazy dog again and again"
        self.assertEqual([n for n in range(5, 60) if len(preview(text, n)) > n], [])

    def test_two_paragraphs_and_a_heading(self):
        self.assertEqual(preview("Title\n=====\n\nIntro\nline.\n\nMore."), "Intro line.")

    def test_only_a_list(self):
        self.assertEqual(preview("* a\n* b"), "")
