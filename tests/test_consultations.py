import json
import unittest
from datetime import datetime
from unittest.mock import Mock

from edupage_api import Edupage
from edupage_api.consultations import ConsultationSlotStatus
from edupage_api.exceptions import (
    ExpiredSessionException,
    MissingDataException,
    NotLoggedInException,
)
from edupage_api.people import UnknownTeacher

CALENDAR_URL = "https://example.edupage.org/calendar/"


class ConsultationsTestCase(unittest.TestCase):
    def setUp(self):
        self.api = Edupage()
        self.api.is_logged_in = True
        self.api.subdomain = "example"
        self.api.session = Mock()
        self.api.data = {
            "dbi": {
                "teachers": {
                    "-1": {
                        "firstname": "Example",
                        "lastname": "Teacher",
                        "classroomid": "",
                    }
                }
            }
        }

    def set_page(self, text, url=CALENDAR_URL):
        self.api.session.post.return_value = Mock(text=text, status_code=200, url=url)

    def get_overview(self, **data):
        data = {"hodinyVsetci": [], "rezervacie": [], **data}
        self.set_page(
            "<script>$j('#jw1').konzultacneHodinyScheduler2("
            f"{json.dumps(data)}); ignored();</script>"
        )

        return self.api.get_consultations()


class ConsultationTests(ConsultationsTestCase):
    def get_consultation(self, consultation=None, **data):
        consultation = {
            "konzultaciaid": 2,
            "ucitelid": "-1",
            "timeframe": "30",
            **(consultation or {}),
        }
        overview = self.get_overview(
            hodinyVsetci={"2026-11-10": [consultation]}, **data
        )

        self.assertEqual(len(overview.consultations), 1)
        return overview.consultations[0]

    def test_consultation(self):
        consultation = self.get_consultation(
            {
                "cas_od": "2026-11-10 13:00:00",
                "cas_do": "2026-11-10 15:00:00",
                "prihlasovanie_odkedy": "2026-11-01 08:00:00",
                "prihlasovanie_dokedy": "",
                "poznamka": "Note",
            }
        )

        self.assertEqual(consultation.consultation_id, "2")
        self.assertEqual(consultation.teacher.name, "Example Teacher")
        self.assertEqual(consultation.starts_at, datetime(2026, 11, 10, 13))
        self.assertEqual(consultation.ends_at, datetime(2026, 11, 10, 15))
        self.assertEqual(consultation.slot_minutes, 30)
        self.assertEqual(consultation.booking_opens_at, datetime(2026, 11, 1, 8))
        self.assertIsNone(consultation.booking_closes_at)
        self.assertEqual(consultation.note, "Note")

    def test_unknown_teacher(self):
        consultation = self.get_consultation(
            {"ucitelid": "-2", "p_meno": "New", "p_priezvisko": "Teacher"}
        )
        self.assertEqual(consultation.teacher, UnknownTeacher("New Teacher"))

    def test_teaches_student(self):
        cases = [
            ({"coUci": {"-1": {"5": {"7": 1}}}}, True),
            ({"coUci": {"-2": {"5": {"7": 1}}}}, False),
            ({"coUci": []}, False),
            ({}, None),
        ]
        for data, expected in cases:
            with self.subTest(data=data):
                consultation = self.get_consultation(**data)
                self.assertIs(consultation.teaches_student, expected)

    def test_day_can_be_a_list_or_an_object(self):
        row = {"konzultaciaid": "2", "ucitelid": "-1", "timeframe": "30"}
        for day in ([row], {"0": row}):
            with self.subTest(day=day):
                overview = self.get_overview(hodinyVsetci={"2026-11-10": day})
                self.assertEqual(len(overview.consultations), 1)

    def test_no_consultations(self):
        for empty in ([], {}):
            with self.subTest(empty=empty):
                overview = self.get_overview(hodinyVsetci=empty)
                self.assertEqual(overview.consultations, [])
                self.assertEqual(overview.reservations, [])

    def test_missing_consultations(self):
        with self.assertRaises(MissingDataException):
            self.get_overview(hodinyVsetci=None)

    def test_unexpected_page(self):
        self.set_page("<html>maintenance</html>")
        with self.assertRaises(MissingDataException):
            self.api.get_consultations()

    def test_expired_session(self):
        self.set_page("", url="https://example.edupage.org/login/")
        with self.assertRaises(ExpiredSessionException):
            self.api.get_consultations()

    def test_not_logged_in(self):
        self.api.is_logged_in = False
        with self.assertRaises(NotLoggedInException):
            self.api.get_consultations()


class ReservationTests(ConsultationsTestCase):
    def reservation(self, **reservation):
        return {
            "konzultaciaid": "2",
            "cas_odkedy": "2026-11-10 13:00:00",
            "visitid": 7,
            **reservation,
        }

    def test_reservation_without_a_listed_consultation(self):
        row = self.reservation(ucitelid="-1", timeframe="30", poznamka="Note")
        reservation = self.get_overview(rezervacie=[row]).reservations[0]

        self.assertEqual(reservation.consultation_id, "2")
        self.assertEqual(reservation.starts_at, datetime(2026, 11, 10, 13))
        self.assertEqual(reservation.visit_id, "7")
        self.assertEqual(reservation.teacher.name, "Example Teacher")
        self.assertEqual(reservation.slot_minutes, 30)
        self.assertEqual(reservation.note, "Note")

    def test_unknown_teacher(self):
        row = self.reservation(ucitelid="-2", teacher_name="New Teacher")
        reservation = self.get_overview(rezervacie=[row]).reservations[0]

        self.assertEqual(reservation.teacher, UnknownTeacher("New Teacher"))

    def test_reservation_with_only_the_required_data(self):
        row = {"konzultaciaid": "2", "cas_rezervacie": "2026-11-10 13:00:00"}
        reservation = self.get_overview(rezervacie=[row]).reservations[0]

        self.assertEqual(reservation.starts_at, datetime(2026, 11, 10, 13))
        self.assertIsNone(reservation.visit_id)
        self.assertIsNone(reservation.teacher)
        self.assertIsNone(reservation.slot_minutes)

    def test_same_reservation_in_both_lists(self):
        row = self.reservation()
        overview = self.get_overview(rezervacie=[row], rezervacieMoje=[row])

        self.assertEqual(len(overview.reservations), 1)

    def test_reservation_without_a_start(self):
        for start in (None, "", "0000-00-00 00:00:00"):
            with self.subTest(start=start):
                with self.assertRaises(MissingDataException):
                    self.get_overview(rezervacie=[self.reservation(cas_odkedy=start)])

    def test_missing_reservations(self):
        self.set_page('x.konzultacneHodinyScheduler2({"hodinyVsetci": []});')
        with self.assertRaises(MissingDataException):
            self.api.get_consultations()


class ConsultationSlotTests(ConsultationsTestCase):
    def get_slots(self, *slots, consultation="3", timezone="Europe/Bratislava"):
        self.set_page("<script>var konzultacieVDni=[];</script>" + "".join(slots))
        self.api.session.get.reset_mock()
        self.api.session.get.return_value = Mock(
            text=f'"timezone":"{timezone}"', status_code=200, url=CALENDAR_URL
        )
        return self.api.get_consultation_slots(consultation)

    def slot(self, classes, consultation_id="3", visit_id="", expires_at=""):
        return (
            f'<div class="timeframe {classes}" data-konzultaciaid="{consultation_id}" '
            f'data-cas="1794312000" data-visitid="{visit_id}" '
            f'data-platnost="{expires_at}"></div>'
        )

    def test_status(self):
        cases = [
            ("free", ConsultationSlotStatus.FREE),
            ("confirmed", ConsultationSlotStatus.RESERVED),
            ("unconfirmed", ConsultationSlotStatus.TEMPORARILY_RESERVED),
            ("free unconfirmed", ConsultationSlotStatus.TEMPORARILY_RESERVED),
            ("mystery", None),
        ]
        for classes, status in cases:
            with self.subTest(classes=classes):
                self.assertEqual(self.get_slots(self.slot(classes))[0].status, status)

    def test_slot(self):
        slot = self.get_slots(
            self.slot("unconfirmed moje", visit_id="7", expires_at="2026-11-10 12:05:00")
        )[0]

        self.assertEqual(slot.consultation_id, "3")
        self.assertEqual(slot.starts_at, datetime(2026, 11, 10, 13))
        self.assertEqual(slot.timestamp, 1794312000)
        self.assertTrue(slot.is_own)
        self.assertFalse(slot.is_closed)
        self.assertEqual(slot.visit_id, "7")
        self.assertEqual(slot.expires_at, datetime(2026, 11, 10, 12, 5))

    def test_closed_slot(self):
        slot = self.get_slots(self.slot("free closed"))[0]

        self.assertTrue(slot.is_closed)
        self.assertFalse(slot.is_own)
        self.assertIsNone(slot.visit_id)
        self.assertIsNone(slot.expires_at)

    def test_attribute_order_and_quotes_do_not_matter(self):
        slots = self.get_slots(
            "<div data-cas='1794312000' data-konzultaciaid='3' class='free timeframe'>"
        )
        self.assertEqual(slots[0].status, ConsultationSlotStatus.FREE)

    def test_other_elements_are_ignored(self):
        slots = self.get_slots(
            self.slot("free", consultation_id="4"),
            '<div class="free" data-konzultaciaid="3" data-cas="1794312000"></div>',
            '<div class="timeframe free" data-konzultaciaid="3"></div>',
        )
        self.assertEqual(slots, [])

    def test_request(self):
        self.get_slots()

        args, kwargs = self.api.session.post.call_args
        self.assertEqual(args[0], CALENDAR_URL)
        self.assertEqual(
            kwargs["params"],
            {"cmd": "KonzultacneHodinyVisit", "konzultaciaids": "3", "asDialog": "1"},
        )
        self.assertEqual(self.api.session.post.call_count, 1)

    def test_accepts_a_consultation(self):
        row = {"konzultaciaid": 3, "ucitelid": "-1", "timeframe": "30"}
        overview = self.get_overview(hodinyVsetci={"2026-11-10": [row]})
        slots = self.get_slots(
            self.slot("free"), consultation=overview.consultations[0]
        )

        self.assertEqual([slot.consultation_id for slot in slots], ["3"])

    def test_timezone_of_the_school(self):
        cases = [
            ("Europe/Bratislava", datetime(2026, 11, 10, 13)),
            ("Europe\\/Bratislava", datetime(2026, 11, 10, 13)),
            ("America/New_York", datetime(2026, 11, 10, 7)),
        ]
        for timezone, starts_at in cases:
            with self.subTest(timezone=timezone):
                slots = self.get_slots(self.slot("free"), timezone=timezone)
                self.assertEqual(slots[0].starts_at, starts_at)

    def test_timezone_request(self):
        self.get_slots(self.slot("free"))
        self.api.session.get.assert_called_once_with(
            CALENDAR_URL, params={"cmd": "KonzultacneHodinyScheduler"}
        )

    def test_timezone_is_not_requested_without_slots(self):
        self.get_slots()
        self.api.session.get.assert_not_called()

    def test_missing_or_unknown_timezone(self):
        for timezone in ("", "Nowhere/Nowhere"):
            with self.subTest(timezone=timezone):
                with self.assertRaises(MissingDataException):
                    self.get_slots(self.slot("free"), timezone=timezone)

    def test_expired_session_when_requesting_the_timezone(self):
        self.set_page("konzultacieVDni" + self.slot("free"))
        self.api.session.get.return_value = Mock(
            text="", status_code=200, url="https://example.edupage.org/login/"
        )
        with self.assertRaises(ExpiredSessionException):
            self.api.get_consultation_slots("3")

    def test_missing_consultation(self):
        self.set_page("<html></html>")
        with self.assertRaises(MissingDataException):
            self.api.get_consultation_slots("3")


if __name__ == "__main__":
    unittest.main()
