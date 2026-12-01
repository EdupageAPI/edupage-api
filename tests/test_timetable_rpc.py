import json
import unittest
from datetime import date
from unittest.mock import Mock

from edupage_api import Edupage
from edupage_api.classes import Class
from edupage_api.exceptions import (
    InsufficientPermissionsException,
    RequestError,
    UnknownServerError,
)


class TimetableResponseTests(unittest.TestCase):
    def setUp(self):
        self.api = Edupage()
        self.api.is_logged_in = True
        self.api.subdomain = "example"
        self.api.data = {"dp": {"year": 2026}}
        self.api.session = Mock()

    def get_timetable(self, response):
        self.api.session.post.return_value.content = json.dumps(response).encode()
        target = Class(1, "1.A", "1.A", None, None, None)

        return self.api.get_timetable(target, date(2026, 10, 12))

    def test_missing_result_raises_unknown_server_error(self):
        for response in ({}, {"r": None}):
            with self.subTest(response=response):
                with self.assertRaisesRegex(UnknownServerError, "incorrect response"):
                    self.get_timetable(response)

    def test_non_object_response_raises_unknown_server_error(self):
        for response in (None, [], "invalid", {"r": []}, {"r": "invalid"}):
            with self.subTest(response=response):
                with self.assertRaises(UnknownServerError):
                    self.get_timetable(response)

    def test_permission_error_raises_insufficient_permissions(self):
        with self.assertRaises(InsufficientPermissionsException):
            self.get_timetable({"r": {"error": "Insuficient privileges"}})

    def test_other_error_keeps_the_message_from_edupage(self):
        with self.assertRaisesRegex(RequestError, "server unavailable"):
            self.get_timetable({"r": {"error": "server unavailable"}})

    def test_empty_timetable(self):
        self.assertEqual(self.get_timetable({"r": {"ttitems": []}}).lessons, [])


if __name__ == "__main__":
    unittest.main()
