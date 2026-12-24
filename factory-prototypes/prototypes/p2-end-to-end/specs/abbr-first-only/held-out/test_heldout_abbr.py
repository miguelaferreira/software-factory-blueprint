import unittest

import markdown


def convert(source, **config):
    return markdown.markdown(source, extensions=["abbr"], extension_configs={"abbr": config})


class HeldOut(unittest.TestCase):
    def test_across_a_list_and_a_paragraph(self):
        self.assertEqual(convert("* API one\n* API two\n\nAPI three\n\n*[API]: Interface", first_only=True),
                         '<ul>\n<li><abbr title="Interface">API</abbr> one</li>\n<li>API two</li>\n</ul>\n<p>API three</p>')

    def test_first_in_a_heading(self):
        self.assertEqual(convert("# The API\n\nThe API is here.\n\n*[API]: Interface", first_only=True),
                         '<h1>The <abbr title="Interface">API</abbr></h1>\n<p>The API is here.</p>')

    def test_nested_first_plain_later(self):
        self.assertEqual(convert("**API** and API and *API*\n\n*[API]: Interface", first_only=True),
                         '<p><strong><abbr title="Interface">API</abbr></strong> and API and <em>API</em></p>')

    def test_one_abbreviation_inside_another(self):
        self.assertEqual(convert("SS and CSS and SS and CSS\n\n*[SS]: Sheets\n*[CSS]: Style", first_only=True),
                         '<p><abbr title="Sheets">SS</abbr> and <abbr title="Style">CSS</abbr> and SS and CSS</p>')

    def test_with_a_glossary(self):
        self.assertEqual(convert("API API", first_only=True, glossary={"API": "Interface"}),
                         '<p><abbr title="Interface">API</abbr> API</p>')

    def test_the_same_converter_twice(self):
        md = markdown.Markdown(extensions=["abbr"], extension_configs={"abbr": {"first_only": True, "glossary": {"API": "Interface"}}})
        first, second = md.convert("API API"), md.reset().convert("API API")
        self.assertEqual([first, second], ['<p><abbr title="Interface">API</abbr> API</p>'] * 2)

    def test_the_default_marks_all(self):
        self.assertEqual(convert("API API\n\n*[API]: Interface"),
                         '<p><abbr title="Interface">API</abbr> <abbr title="Interface">API</abbr></p>')
