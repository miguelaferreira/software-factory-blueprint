import unittest

import markdown


def convert(source, *more):
    return markdown.markdown(source, extensions=["attr_list", *more])


class HeldOut(unittest.TestCase):
    def test_heading_ending_in_code(self):
        self.assertEqual(convert("### `x` y ### {: .k }"), '<h3 class="k"><code>x</code> y</h3>')

    def test_table_cells(self):
        html = convert("a { .x } | b\n- | -\n1 | *2* z { .y }", "tables")
        self.assertIn('<th class="x">a</th>', html)
        self.assertIn('<td class="y"><em>2</em> z</td>', html)

    def test_definition_term(self):
        self.assertIn('<dt class="t">Term</dt>', convert("Term { .t }\n: Meaning", "def_list"))

    def test_item_with_nested_ordered_list_and_an_element(self):
        self.assertIn('<li id="i"><strong>a</strong> b<ol>', convert("* **a** b\n{ #i }\n    1. c"))

    def test_item_whose_first_child_is_a_list_after_text(self):
        self.assertIn('<li class="p">a<ul>', convert("* a\n{ .p }\n    * b"))

    def test_paragraph_with_a_brace_too_many(self):
        self.assertEqual(convert("Text *a* b\n{ .n } }"), "<p>Text <em>a</em> b\n{ .n } }</p>")

    def test_hashes_stay_in_a_paragraph(self):
        self.assertEqual(convert("Text #\n{ .n }"), '<p class="n">Text #</p>')

    def test_inline_elements(self):
        self.assertEqual(convert("*a*{ .n } b"), '<p><em class="n">a</em> b</p>')
