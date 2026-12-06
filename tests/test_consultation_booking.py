import json
import time
import unittest
from unittest.mock import Mock

from requests import ConnectionError, Timeout

from edupage_api import Edupage
from edupage_api.consultations import ConsultationReservation
from edupage_api.exceptions import (
    AlreadyReservedException,
    ConsultationClosedException,
    ConsultationException,
    ConsultationSlotNotFoundException,
    ConsultationSlotTakenException,
    ExpiredSessionException,
    MissingDataException,
    NotLoggedInException,
    RequestError,
    ReservationNotFoundException,
    UncertainReservationException,
)

CALENDAR_URL = "https://example.edupage.org/calendar/"
LOGIN_URL = "https://example.edupage.org/login/"

START = int(time.time()) + 3 * 24 * 60 * 60
NEXT_START = START + 30 * 60

FORM_SCRIPT = (
    r"$j.post('\/calendar\/?cmd=Other&jwid=other&akcia=other',{});"
    r"$j.post('\/calendar\/?jwid=form-id&asDialog=1"
    r"&cmd=KonzultacneHodinyVisit&akcia=rezervuj',{});"
)


def slot(classes="free", timestamp=START, visit_id=""):
    return (
        f'<div class="timeframe {classes}" data-konzultaciaid="3" '
        f'data-cas="{timestamp}" data-visitid="{visit_id}"></div>'
    )


def page(*slots, script=FORM_SCRIPT, status=200, url=CALENDAR_URL):
    text = (
        f"<script>var konzultacieVDni=[];{script}</script>{''.join(slots)}"
    )
    return Mock(text=text, status_code=status, url=url)


def reply(data, text="", status=200, url=CALENDAR_URL):
    return Mock(
        text=text, status_code=status, url=url, json=Mock(return_value=data)
    )


def html_reply():
    error = json.JSONDecodeError("Not JSON", "", 0)
    return Mock(
        text="<html>", status_code=200, url=CALENDAR_URL, json=Mock(side_effect=error)
    )


FREE_PAGE = page(slot(), slot(timestamp=NEXT_START))
BOOKED_PAGE = page(slot("confirmed moje", visit_id="7"), slot(timestamp=NEXT_START))
HELD = reply({"status": "ok", "data": {"visitid": 7}})
OK = reply({"status": "ok"})


class BookingTestCase(unittest.TestCase):
    def setUp(self):
        self.api = Edupage()
        self.api.is_logged_in = True
        self.api.subdomain = "example"
        self.api.session = Mock()
        self.api.session.get.return_value = reply(
            None, text='"timezone":"Europe/Bratislava"'
        )

    def set_responses(self, *responses):
        self.api.session.post.reset_mock()
        self.api.session.post.side_effect = responses

    def get_writes(self):
        writes = []
        for call in self.api.session.post.call_args_list:
            if "akcia" in call.kwargs["params"]:
                writes.append((call.kwargs["params"]["akcia"], call.kwargs["data"]))

        return writes


class BookTests(BookingTestCase):
    def book(self, *responses):
        self.set_responses(FREE_PAGE)
        free_slot = self.api.get_consultation_slots("3")[0]

        self.set_responses(*responses)
        return free_slot.book(self.api)

    def assert_uncertain(self, visit_id, *responses):
        with self.assertRaises(UncertainReservationException) as context:
            self.book(*responses)

        self.assertEqual(context.exception.visit_id, visit_id)

    def assert_not_written(self, exception, *responses):
        with self.assertRaises(exception):
            self.book(*responses)

        self.assertEqual(self.get_writes(), [])

    def test_book(self):
        reservation = self.book(FREE_PAGE, HELD, OK, BOOKED_PAGE)

        self.assertEqual(reservation.consultation_id, "3")
        self.assertEqual(reservation.visit_id, "7")
        self.assertEqual(
            self.get_writes(),
            [
                ("rezervuj", {"konzultaciaid": "3", "cas": str(START)}),
                ("confirm", {"visitids": "7"}),
            ],
        )

    def test_write_request(self):
        self.book(FREE_PAGE, HELD, OK, BOOKED_PAGE)

        hold = self.api.session.post.call_args_list[1]
        self.assertEqual(hold.args[0], CALENDAR_URL)
        self.assertEqual(
            hold.kwargs["params"],
            {
                "cmd": "KonzultacneHodinyVisit",
                "jwid": "form-id",
                "asDialog": "1",
                "akcia": "rezervuj",
            },
        )

    def test_slot_is_not_free_anymore(self):
        for classes in ("confirmed", "unconfirmed", "free unconfirmed", "mystery"):
            with self.subTest(classes=classes):
                self.assert_not_written(
                    ConsultationSlotTakenException, page(slot(classes))
                )

    def test_closed_slot(self):
        self.assert_not_written(
            ConsultationClosedException, page(slot("free closed"))
        )

    def test_slot_does_not_exist_anymore(self):
        self.assert_not_written(
            ConsultationSlotNotFoundException, page(slot(timestamp=NEXT_START))
        )

    def test_existing_reservation(self):
        self.assert_not_written(
            AlreadyReservedException,
            page(slot(), slot("confirmed moje", NEXT_START, "8")),
        )

    def test_past_slot(self):
        self.set_responses(page(slot(timestamp=int(time.time()) - 60)))
        past_slot = self.api.get_consultation_slots("3")[0]

        self.set_responses()
        with self.assertRaises(ConsultationClosedException):
            past_slot.book(self.api)
        self.api.session.post.assert_not_called()

    def test_missing_form_id(self):
        for script in (
            "",
            "$j.post('/calendar/?jwid=other&akcia=other',{});",
            "$j.post('/calendar/?asDialog=1&akcia=rezervuj',{});",
        ):
            with self.subTest(script=script):
                self.assert_not_written(
                    MissingDataException, page(slot(), script=script)
                )

    def test_failure_before_writing(self):
        self.assert_not_written(ExpiredSessionException, page(url=LOGIN_URL))
        self.assert_not_written(RequestError, page(status=500))
        self.assert_not_written(MissingDataException, reply(None, text="<html>"))

    def test_session_expired_at_hold(self):
        with self.assertRaises(ExpiredSessionException):
            self.book(FREE_PAGE, reply(None, url=LOGIN_URL))

    def test_rejected_hold_keeps_the_message_from_edupage(self):
        for data in ({}, [], "text", None):
            with self.subTest(data=data):
                response = {"status": "fail", "data": data, "message": "Obsadené"}
                with self.assertRaisesRegex(ConsultationException, "Obsadené") as context:
                    self.book(FREE_PAGE, reply(response))

                self.assertNotIsInstance(
                    context.exception, UncertainReservationException
                )
                self.assertEqual(len(self.get_writes()), 1)

    def test_uncertain_hold(self):
        for response in (
            Timeout(),
            ConnectionError(),
            reply(None, status=500),
            html_reply(),
            reply([]),
            reply({}),
            reply({"data": {"visitid": 7}}),
            reply({"status": "ok"}),
            reply({"status": "ok", "data": []}),
            reply({"status": "ok", "data": {"visitid": ""}}),
        ):
            with self.subTest(response=response):
                self.assert_uncertain(None, FREE_PAGE, response)
                self.assertEqual(len(self.get_writes()), 1)

    def test_uncertain_confirmation(self):
        for response in (
            Timeout(),
            reply(None, url=LOGIN_URL),
            reply(None, status=500),
            reply({"status": "fail"}),
            reply({}),
            reply([]),
            html_reply(),
        ):
            with self.subTest(response=response):
                self.assert_uncertain("7", FREE_PAGE, HELD, response)
                self.assertEqual(len(self.get_writes()), 2)

    def test_uncertain_verification(self):
        for response in (
            Timeout(),
            page(url=LOGIN_URL),
            page(status=500),
            reply(None, text="<html>"),
            page(),
            FREE_PAGE,
            page(slot("unconfirmed moje", visit_id="7")),
            page(slot("confirmed", visit_id="7")),
            page(slot("confirmed moje", visit_id="8")),
            page(slot("confirmed moje", NEXT_START, "7")),
            page(slot("confirmed moje", "invalid", "7")),
        ):
            with self.subTest(response=response):
                self.assert_uncertain("7", FREE_PAGE, HELD, OK, response)

    def test_login_page_lookalikes_are_not_an_expired_session(self):
        for confirmation in (
            reply({"status": "ok"}, text='<input type="password">'),
            reply({"status": "ok"}, url=f"{CALENDAR_URL}?return=/login/"),
        ):
            with self.subTest(confirmation=confirmation):
                reservation = self.book(FREE_PAGE, HELD, confirmation, BOOKED_PAGE)
                self.assertEqual(reservation.visit_id, "7")

    def test_not_logged_in(self):
        self.set_responses(FREE_PAGE)
        free_slot = self.api.get_consultation_slots("3")[0]

        self.api.is_logged_in = False
        with self.assertRaises(NotLoggedInException):
            free_slot.book(self.api)


class UncertainReservationTests(unittest.TestCase):
    def test_is_not_caught_as_a_rejected_booking(self):
        self.assertFalse(
            issubclass(UncertainReservationException, ConsultationException)
        )


class CancelTests(BookingTestCase):
    def cancel(self, *responses, visit_id="7"):
        self.set_responses(*responses)
        ConsultationReservation("3", None, visit_id).cancel(self.api)

    def assert_uncertain(self, *responses):
        with self.assertRaises(UncertainReservationException) as context:
            self.cancel(*responses)

        self.assertEqual(context.exception.visit_id, "7")
        self.assertEqual(len(self.get_writes()), 1)

    def assert_not_written(self, exception, *responses, **kwargs):
        with self.assertRaises(exception):
            self.cancel(*responses, **kwargs)

        self.assertEqual(self.get_writes(), [])

    def test_cancel(self):
        self.cancel(BOOKED_PAGE, OK, FREE_PAGE)
        self.assertEqual(self.get_writes(), [("zrus", {"konzultaciaid": "3"})])

    def test_unrecognized_reply_is_verified(self):
        for response in (html_reply(), reply([]), reply({})):
            with self.subTest(response=response):
                self.cancel(BOOKED_PAGE, response, FREE_PAGE)

    def test_not_the_only_own_reservation(self):
        own_slot = slot("confirmed moje", visit_id="7")
        other_own_slot = slot("confirmed moje", NEXT_START, "8")
        for slots in (
            [],
            [slot()],
            [other_own_slot],
            [slot("confirmed", visit_id="7")],
            [own_slot, other_own_slot],
        ):
            with self.subTest(slots=slots):
                self.assert_not_written(ReservationNotFoundException, page(*slots))

    def test_reservation_without_a_visit_id(self):
        self.assert_not_written(
            ReservationNotFoundException, page(slot("confirmed moje")), visit_id=None
        )

    def test_missing_form_id(self):
        booked_page = page(slot("confirmed moje", visit_id="7"), script="")
        self.assert_not_written(MissingDataException, booked_page)

    def test_rejected(self):
        with self.assertRaisesRegex(ConsultationException, "Nedá sa") as context:
            self.cancel(BOOKED_PAGE, reply({"status": "fail", "message": "Nedá sa"}))

        self.assertNotIsInstance(context.exception, UncertainReservationException)

    def test_session_expired(self):
        with self.assertRaises(ExpiredSessionException):
            self.cancel(BOOKED_PAGE, reply(None, url=LOGIN_URL))

    def test_uncertain_cancellation(self):
        self.assert_uncertain(BOOKED_PAGE, Timeout())
        self.assert_uncertain(BOOKED_PAGE, reply(None, status=500))

    def test_uncertain_verification(self):
        for response in (
            Timeout(),
            page(url=LOGIN_URL),
            page(status=500),
            reply(None, text="<html>"),
            page(),
            page(slot(timestamp=NEXT_START)),
            BOOKED_PAGE,
            page(slot("free", "invalid")),
        ):
            with self.subTest(response=response):
                self.assert_uncertain(BOOKED_PAGE, OK, response)


if __name__ == "__main__":
    unittest.main()
