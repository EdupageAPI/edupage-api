import json
import unittest
from datetime import datetime
from unittest.mock import Mock

from edupage_api import Edupage
from edupage_api.exceptions import (
    ExpiredSessionException,
    MissingDataException,
    NotLoggedInException,
    RequestError,
)
from edupage_api.registrations import (
    AllowedParticipants,
    RegistrationHistory,
    RegistrationSelectionStatus,
)


def widget_page(widget, data):
    return f"<script>$j('#jw1').{widget}({json.dumps(data)}); ignored();</script>"


def response(text="", data=None, status=200, url="https://example.edupage.org/signin/"):
    return Mock(text=text, status_code=status, url=url, json=Mock(return_value=data))


def home_page(**kwargs):
    form_url = "/signin/?jwid=form-id&cmd=SigninHome"
    return response(widget_page("signinHome", {"formurl": form_url}), **kwargs)


class RegistrationsTestCase(unittest.TestCase):
    def setUp(self):
        self.api = Edupage()
        self.api.is_logged_in = True
        self.api.subdomain = "example"
        self.api.session = Mock()

    def set_responses(self, *responses):
        self.api.session.post.side_effect = responses

    def registration_page(self, action=None, **data):
        action = {"actionid": "1", "name": "Survey ); { }", **(action or {})}
        return response(
            widget_page("signinactionplayer", {"actionData": action, **data})
        )

    def get_registration(self, action=None, **data):
        self.set_responses(self.registration_page(action, **data))
        return self.api.get_registration("1")


class RegistrationTests(RegistrationsTestCase):
    def test_registration(self):
        registration = self.get_registration(
            {
                "note": "Note",
                "time_from": "2026-10-01 09:00:00",
                "time_to": "2026-11-01 18:00:00",
                "active": "1",
            },
            votable=True,
            parentConfirmed=False,
        )

        self.assertEqual(registration.registration_id, "1")
        self.assertEqual(registration.name, "Survey ); { }")
        self.assertEqual(registration.note, "Note")
        self.assertEqual(registration.opens_at, datetime(2026, 10, 1, 9))
        self.assertEqual(registration.closes_at, datetime(2026, 11, 1, 18))
        self.assertTrue(registration.is_active)
        self.assertTrue(registration.can_vote)
        self.assertFalse(registration.is_parent_confirmed)

    def test_request(self):
        self.set_responses(self.registration_page())
        self.api.get_registration("a/1")

        args, kwargs = self.api.session.post.call_args
        self.assertEqual(args[0], "https://example.edupage.org/signin/")
        self.assertEqual(
            kwargs["params"], {"cmd": "SigninActionPlayer", "actionid": "a/1"}
        )

    def test_empty_values(self):
        for empty in (None, [], ""):
            with self.subTest(empty=empty):
                registration = self.get_registration(
                    {"time_from": "", "time_to": None, "targets": empty},
                    selection=empty,
                )

                self.assertIsNone(registration.opens_at)
                self.assertIsNone(registration.closes_at)
                self.assertEqual(registration.targets, [])
                self.assertEqual(registration.selections, [])

    def test_unexpected_date_does_not_fail_the_registration(self):
        for date in ("0000-00-00 00:00:00", "something"):
            with self.subTest(date=date):
                registration = self.get_registration({"time_to": date, "active": True})

                self.assertIsNone(registration.closes_at)
                self.assertTrue(registration.is_active)

    def test_missing_registration(self):
        for page in ("<html></html>", widget_page("signinactionplayer", {})):
            with self.subTest(page=page):
                self.set_responses(response(page))
                with self.assertRaises(MissingDataException):
                    self.api.get_registration("1")


class AllowedParticipantsTests(RegistrationsTestCase):
    def get_allowed_participants(self, data):
        return self.get_registration({"data": data}).allowed_participants

    def test_known_values(self):
        for allowed_participants in AllowedParticipants:
            for value in (allowed_participants.value, int(allowed_participants.value)):
                with self.subTest(value=value):
                    self.assertEqual(
                        self.get_allowed_participants({"parents_block": value}),
                        allowed_participants,
                    )

    def test_unknown_values(self):
        for data in ({"parents_block": "9"}, {}, [], None):
            with self.subTest(data=data):
                self.assertIsNone(self.get_allowed_participants(data))


class RegistrationTargetTests(RegistrationsTestCase):
    def get_target(self, **target):
        target = {"targetid": 1, "name": "Target", **target}
        return self.get_registration({"targets": [target]}).targets[0]

    def test_question(self):
        question = {"type": "multiple", "text": "Pick"}
        target = self.get_target(data={"type": "card", "content": question})

        self.assertEqual(target.target_id, "1")
        self.assertEqual(target.question, question)

    def test_target_without_question(self):
        for data in ({"type": "other", "content": {}}, [], None):
            with self.subTest(data=data):
                self.assertIsNone(self.get_target(data=data).question)

    def test_counts(self):
        target = self.get_target(
            min_users="", max_users="20", confirmed_count=5, reserved_count="0"
        )

        self.assertIsNone(target.min_users)
        self.assertEqual(target.max_users, 20)
        self.assertEqual(target.confirmed_count, 5)
        self.assertEqual(target.reserved_count, 0)


class RegistrationSelectionTests(RegistrationsTestCase):
    def get_selection(self, **selection):
        return self.get_registration(selection={"1": selection}).selections[0]

    def test_status(self):
        for status in RegistrationSelectionStatus:
            with self.subTest(status=status):
                self.assertEqual(self.get_selection(stav=status.value).status, status)

    def test_unknown_status(self):
        self.assertIsNone(self.get_selection(stav="something").status)
        self.assertIsNone(self.get_selection().status)

    def test_answers(self):
        cases = [
            ('{"choice": [2]}', {"choice": [2]}),
            ({"choice": [2]}, {"choice": [2]}),
            ("", None),
            (None, None),
        ]
        for answers, expected in cases:
            with self.subTest(answers=answers):
                selection = self.get_selection(stav="answered", answers=answers)
                self.assertEqual(selection.answers, expected)

    def test_dates(self):
        selection = self.get_selection(
            parent_confirmed="2026-10-01 10:00:00", reserved_till="2026-10-01 10:05:00"
        )

        self.assertEqual(selection.parent_confirmed_at, datetime(2026, 10, 1, 10))
        self.assertEqual(selection.reserved_until, datetime(2026, 10, 1, 10, 5))


class RegistrationListTests(RegistrationsTestCase):
    def test_no_registrations(self):
        self.set_responses(home_page(), response(data={"actions": []}))
        self.assertEqual(self.api.get_registrations(), [])

        kwargs = self.api.session.post.call_args.kwargs
        self.assertEqual(
            kwargs["params"],
            {"cmd": "SigninHome", "jwid": "form-id", "akcia": "getData"},
        )
        self.assertEqual(kwargs["data"], {"pohlad": "openableActions"})

    def test_duplicate_registrations_are_requested_once(self):
        self.set_responses(
            home_page(),
            response(data={"actions": [{"actionid": 1}, {"actionid": "1"}]}),
            self.registration_page(),
        )

        self.assertEqual(len(self.api.get_registrations()), 1)

    def test_history(self):
        item = {
            "actionid": 1,
            "action_name": "Action",
            "timestamp": "2026-10-01 09:00:00",
        }
        self.set_responses(home_page(), response(data={"history": [item]}))

        self.assertEqual(
            self.api.get_registration_history(),
            [RegistrationHistory("1", "Action", datetime(2026, 10, 1, 9))],
        )
        self.assertEqual(
            self.api.session.post.call_args.kwargs["data"], {"pohlad": "history"}
        )

    def test_missing_list_raises_missing_data(self):
        for data in ({}, [], None):
            with self.subTest(data=data):
                self.set_responses(home_page(), response(data=data))
                with self.assertRaises(MissingDataException):
                    self.api.get_registrations()

    def test_missing_form_id(self):
        self.set_responses(response(widget_page("signinHome", {"formurl": "/signin/"})))
        with self.assertRaises(MissingDataException):
            self.api.get_registrations()


class RegistrationSessionTests(RegistrationsTestCase):
    def test_login_page_means_expired_session(self):
        for path in ("/login", "/login/", "/login/index.php"):
            with self.subTest(path=path):
                self.set_responses(response(url=f"https://example.edupage.org{path}"))
                with self.assertRaises(ExpiredSessionException):
                    self.api.get_registrations()

    def test_login_in_the_query_is_not_an_expired_session(self):
        page = home_page(url="https://example.edupage.org/signin/?return=/login/")
        self.set_responses(page, response(data={"actions": []}))

        self.assertEqual(self.api.get_registrations(), [])

    def test_password_input_is_not_an_expired_session(self):
        page = home_page()
        page.text += '<input type="password">'
        self.set_responses(page, response(data={"actions": []}))

        self.assertEqual(self.api.get_registrations(), [])

    def test_error_status(self):
        self.set_responses(response(status=500))
        with self.assertRaises(RequestError):
            self.api.get_registrations()

    def test_not_logged_in(self):
        self.api.is_logged_in = False
        with self.assertRaises(NotLoggedInException):
            self.api.get_registrations()


if __name__ == "__main__":
    unittest.main()
