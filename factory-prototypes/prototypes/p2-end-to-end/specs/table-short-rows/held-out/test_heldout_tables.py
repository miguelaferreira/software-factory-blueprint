import re
import unittest

import markdown


def rows(source, **config):
    html = markdown.markdown(source, extensions=["tables"], extension_configs={"tables": config})
    return [re.findall(r"<t[dh][^>]*>.*?</t[dh]>", row) for row in html.split("<tr>")[1:]]


class HeldOut(unittest.TestCase):
    def test_a_short_row_between_full_ones(self):
        self.assertEqual([len(r) for r in rows("a | b\n- | -\n1 | 2\n| 3\n4 | 5")], [2, 2, 2, 2])

    def test_each_added_cell_has_its_own_alignment(self):
        self.assertEqual(rows("| a | b | c |\n| - | :-: | :- |\n| 1 |")[1],
                         ["<td>1</td>", '<td style="text-align: center;"></td>', '<td style="text-align: left;"></td>'])

    def test_with_the_align_attribute(self):
        self.assertEqual(rows("a | b\n- | -:\n1", use_align_attribute=True)[1:], [["<td>1</td>", '<td align="right"></td>']])

    def test_inline_markup_before_the_gap(self):
        self.assertEqual(rows("a | b | c\n- | - | -\n*x* | `y`")[1], ["<td><em>x</em></td>", "<td><code>y</code></td>", "<td></td>"])

    def test_a_long_row_is_still_cut(self):
        self.assertEqual(rows("a | b\n- | -\n1 | 2 | 3")[1], ["<td>1</td>", "<td>2</td>"])

    def test_an_escaped_pipe_is_no_cell(self):
        self.assertEqual(rows("a | b | c\n- | - | -\n1 \\| 2 | 3")[1][-1], "<td></td>")
