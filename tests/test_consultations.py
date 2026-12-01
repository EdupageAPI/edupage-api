"""Synthetic fixtures based on observed response shapes; no account data."""

import json
import unittest
from unittest.mock import Mock

from edupage_api import Edupage
from edupage_api.consultations import Consultations
from edupage_api.exceptions import MissingDataException


def html(widget, data):
    return (
        '<script>$("#fixture").'
        + widget
        + "("
        + json.dumps(data)
        + "); ignored();</script>"
    )


def response(text="", data=None, status=200, url="https://school.edupage.org/signin/"):
    return Mock(text=text, status_code=status, url=url, json=Mock(return_value=data))


class ConsultationTests(unittest.TestCase):
    def setUp(self):
        self.api = Edupage()
        self.api.is_logged_in = True
        self.api.subdomain = "school"
        self.api.session = Mock()
        self.module = Consultations(self.api)

    def set_responses(self, *responses):
        self.api.session.post.side_effect = responses

    def test_unexpected_html(self):
        self.set_responses(response("<html>maintenance</html>"))
        with self.assertRaises(MissingDataException):
            self.module.get_consultations()

    def test_consultation_overview_and_dedup_own_reservations(self):
        booking = {
            "konzultaciaid": "2",
            "cas_odkedy": "2026-11-10 13:00:00",
            "visitid": "v1",
        }
        row = {
            "konzultaciaid": "2",
            "ucitelid": "-1",
            "p_meno": "Example",
            "p_priezvisko": "Teacher",
            "cas_od": "2026-11-10 13:00:00",
            "cas_do": "2026-11-10 15:00:00",
            "timeframe": "30",
        }
        self.set_responses(
            response(
                html(
                    "konzultacneHodinyScheduler2",
                    {
                        "hodinyVsetci": {
                            "2026-11-10": [row, {**row, "konzultaciaid": "3"}]
                        },
                        "rezervacie": [booking],
                        "rezervacieMoje": [booking],
                    },
                )
            )
        )
        result = self.api.get_consultations()
        self.assertEqual(len(result.consultations), 2)
        self.assertEqual(len(result.reservations), 1)
        self.assertIsNone(result.consultations[0].booking_closes_at)

    def test_empty_consultations(self):
        self.set_responses(
            response(
                html(
                    "konzultacneHodinyScheduler2",
                    {"hodinyVsetci": {}, "rezervacie": []},
                )
            )
        )
        result = self.module.get_consultations()
        self.assertEqual(result.consultations, [])
        self.assertEqual(result.reservations, [])

    def test_slots_and_unknown_state(self):
        # Free state observed live; occupied variants are synthetic contract tests.
        states = [
            "free",
            "confirmed",
            "confirmed moje",
            "unconfirmed moje",
            "mystery closed",
        ]
        slots = "".join(
            f'<div class="timeframe {state}" data-konzultaciaid="3" '
            f'data-cas="{1794312000 + i * 1800}" data-visitid="" data-platnost=""></div>'
            for i, state in enumerate(states)
        )
        self.set_responses(response("<script>var konzultacieVDni=[];</script>" + slots))
        result = self.api.get_consultation_slots("3")
        self.assertEqual(
            [s.status for s in result],
            ["free", "reserved", "reserved", "temporary", "unknown"],
        )
        self.assertTrue(result[2].own)
        self.assertTrue(result[4].closed)
        self.assertEqual(result[0].starts_at.isoformat(), "2026-11-10T12:00:00+00:00")
        self.assertEqual(self.api.session.post.call_count, 1)
        self.assertNotIn("akcia=", self.api.session.post.call_args.args[0])

    def get_consultations(self, **data):
        data = {"hodinyVsetci": {}, "rezervacie": [], **data}
        self.set_responses(response(html("konzultacneHodinyScheduler2", data)))

        return self.api.get_consultations().consultations

    def consultation_row(self):
        return {"konzultaciaid": "2", "ucitelid": "-1", "timeframe": "30"}

    def test_no_consultations_serialised_as_array(self):
        self.assertEqual(self.get_consultations(hodinyVsetci=[]), [])

    def test_day_can_be_a_list_or_an_object(self):
        row = self.consultation_row()
        for day in ([row], {"0": row}):
            with self.subTest(day=day):
                consultations = self.get_consultations(
                    hodinyVsetci={"2026-11-10": day}
                )
                self.assertEqual([c.consultation_id for c in consultations], ["2"])

    def test_teaches_student(self):
        cases = [
            ({"coUci": {"-1": {"5": {"7": 1}}}}, True),
            ({"coUci": {"-2": {"5": {"7": 1}}}}, False),
            ({"coUci": []}, False),
            ({}, None),
        ]
        for data, expected in cases:
            with self.subTest(data=data):
                consultations = self.get_consultations(
                    hodinyVsetci={"2026-11-10": [self.consultation_row()]}, **data
                )
                self.assertIs(consultations[0].teaches_student, expected)
