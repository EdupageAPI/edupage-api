import unittest
from unittest.mock import Mock

from edupage_api import Edupage
from edupage_api.exceptions import InvalidChildException, NotParentException
from edupage_api.login_session import LoginSession
from edupage_api.parent import SchoolChild

from test_parent_school_accounts import MY_ACCOUNT_PAGE, landing_page, response


class ChildrenTests(unittest.TestCase):
    def setUp(self):
        self.api = Edupage()
        self.api.is_logged_in = True
        self.api.subdomain = "school-b"
        self.api.username = "parent@example.com"
        self.api.data = {"userid": "Rodic-1", "parentStudentids": [2001, 2002]}
        self.api._selected_child_id = 2002
        self.api.session = Mock()

    def test_children_of_all_schools(self):
        self.api.session.get.return_value = response(text=MY_ACCOUNT_PAGE)

        self.assertEqual(
            self.api.get_children(),
            [
                SchoolChild(1001, "Anna Testová", "school-a"),
                SchoolChild(2001, "Boris Test", "school-b"),
                SchoolChild(2002, "Cyril Test", "school-b"),
            ],
        )

    def test_selected_child_is_from_the_current_school(self):
        self.api.session.get.return_value = response(text=MY_ACCOUNT_PAGE)

        self.assertEqual(
            self.api.get_selected_child(), SchoolChild(2002, "Cyril Test", "school-b")
        )

    def test_unknown_selected_child(self):
        self.api.session.get.return_value = response(text=MY_ACCOUNT_PAGE)
        self.api._selected_child_id = 1001

        self.assertIsNone(self.api.get_selected_child())

    def test_switch_to_child_in_the_current_school(self):
        self.api.session.get.side_effect = [
            response(text="OK"),
            response(text=landing_page("Rodic-1", (2001, 2002), logged_child=2001)),
        ]

        self.api.switch_to_child(SchoolChild(2001, "Boris Test", "school-b"))

        self.assertEqual(self.api._selected_child_id, 2001)
        (switch_args, switch_kwargs), (user_args, _) = [
            (c.args, c.kwargs) for c in self.api.session.get.call_args_list
        ]
        self.assertEqual(
            switch_args[0], "https://school-b.edupage.org/login/switchchild"
        )
        self.assertEqual(switch_kwargs["params"], {"studentid": 2001})
        self.assertEqual(user_args[0], "https://school-b.edupage.org/user")

    def test_switch_to_child_reloads_the_childs_data(self):
        self.api.data["dp"] = {"plan": "first child"}
        self.api.session.get.side_effect = [
            response(text="OK"),
            response(text=landing_page("Rodic-1", (2001, 2002), logged_child=2001)),
        ]

        self.api.switch_to_child(2001)

        self.assertNotIn("dp", self.api.data)

    def test_switch_to_child_in_another_school_switches_the_school_first(self):
        self.api.session.get.side_effect = [
            response(text=MY_ACCOUNT_PAGE),
            response("https://school-a.edupage.org/user/?c2fa", landing_page()),
            response(text="OK"),
            response(text=landing_page()),
        ]

        self.api.switch_to_child(SchoolChild(1001, "Anna Testová", "school-a"))

        self.assertEqual(self.api.subdomain, "school-a")
        self.assertEqual(self.api._selected_child_id, 1001)
        args, _ = self.api.session.get.call_args_list[2]
        self.assertEqual(args[0], "https://school-a.edupage.org/login/switchchild")

    def test_refused_child_switch_raises(self):
        self.api.session.get.return_value = response(text="ERROR")

        with self.assertRaises(InvalidChildException):
            self.api.switch_to_child(-99)

        self.assertEqual(self.api._selected_child_id, 2002)

    def test_not_a_parent_raises(self):
        self.api.data = {"userid": "Student-1"}

        with self.assertRaises(NotParentException):
            self.api.get_children()


class LoggedChildTests(unittest.TestCase):
    def parse(self, page):
        api = Edupage()
        api._selected_child_id = 5
        LoginSession(api).parse_login_data(page)
        return api._selected_child_id

    def test_parent_gets_the_child_edupage_selected(self):
        self.assertEqual(self.parse(landing_page(logged_child=-7)), -7)

    def test_student_has_no_selected_child(self):
        self.assertIsNone(self.parse(landing_page("Student-7", (), logged_child=7)))

    def test_page_without_logged_child(self):
        page = landing_page().replace('"loggedChild"', '"other"')

        self.assertIsNone(self.parse(page))


if __name__ == "__main__":
    unittest.main()
