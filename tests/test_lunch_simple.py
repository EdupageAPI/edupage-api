import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from runpy import run_path
from types import SimpleNamespace
from unittest.mock import Mock, patch


EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "lunch_simple.py"


class LunchSimpleExampleTests(unittest.TestCase):
    def run_example(self, meals):
        with patch("edupage_api.Edupage") as edupage_cls:
            edupage = edupage_cls.return_value
            edupage.__enter__.return_value = edupage
            edupage.get_meals.return_value = meals
            with redirect_stdout(StringIO()) as output:
                run_path(str(EXAMPLE))
            return edupage, output.getvalue()

    def test_no_meals(self):
        edupage, output = self.run_example(None)
        self.assertIn("No meals available today.", output)
        edupage.__exit__.assert_called_once()

    def test_lunch_without_snack(self):
        edupage, output = self.run_example(
            SimpleNamespace(lunch=SimpleNamespace(menus=["Lunch"]), snack=None)
        )
        self.assertEqual(output, "['Lunch']\n")
        edupage.__exit__.assert_called_once()

    def test_snack_without_lunch(self):
        snack = Mock(menus=["Snack"])
        edupage, output = self.run_example(SimpleNamespace(lunch=None, snack=snack))
        self.assertEqual(output, "['Snack']\n")
        snack.sign_off.assert_called_once_with(edupage)
        edupage.__exit__.assert_called_once()
