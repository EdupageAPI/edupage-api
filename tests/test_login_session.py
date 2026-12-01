import unittest
from unittest.mock import Mock

from requests import Timeout

from edupage_api import Edupage
from edupage_api.exceptions import BadCredentialsException
from edupage_api.login_session import LoginSession


class ReloadDataTests(unittest.TestCase):
    def setUp(self):
        self.api = Edupage()
        self.api.is_logged_in = True
        self.api.data = {"userid": "Student-1"}
        self.api.session = Mock()

    def reload_data(self):
        LoginSession(self.api).reload_data("example", "session-id", "username")

    def assert_logged_out(self):
        self.assertFalse(self.api.is_logged_in)
        self.assertIsNone(self.api.data)

    def test_expired_session_clears_previous_login(self):
        self.api.session.get.return_value.content = b'<form id="login"></form>'

        with self.assertRaises(BadCredentialsException):
            self.reload_data()

        self.assert_logged_out()

    def test_timeout_clears_previous_login(self):
        self.api.session.get.side_effect = Timeout()

        with self.assertRaises(Timeout):
            self.reload_data()

        self.assert_logged_out()

    def test_valid_session_replaces_previous_login(self):
        self.api.session.get.return_value.content = b'userhome({"userid":"Student-2"});'

        self.reload_data()

        self.assertTrue(self.api.is_logged_in)
        self.assertEqual(self.api.get_user_id(), "Student-2")


if __name__ == "__main__":
    unittest.main()
