import unittest

from edupage_api.exceptions import MissingDataException
from edupage_api.module import ModuleHelper


class ParseInlineJsonTests(unittest.TestCase):
    def test_parses_object_passed_to_marker(self):
        html = '<script>$j("#x").widget({"a": "} {", "b": {"c": [1]}});\n});</script>'

        self.assertEqual(
            ModuleHelper.parse_inline_json(html, ".widget("),
            {"a": "} {", "b": {"c": [1]}},
        )

    def test_uses_first_occurrence(self):
        html = 'x.widget({"n": 1}); x.widget({"n": 2});'

        self.assertEqual(ModuleHelper.parse_inline_json(html, ".widget("), {"n": 1})

    def test_missing_marker_raises(self):
        with self.assertRaises(MissingDataException):
            ModuleHelper.parse_inline_json("<html></html>", ".widget(")


if __name__ == "__main__":
    unittest.main()
