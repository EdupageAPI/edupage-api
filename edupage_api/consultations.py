import time
from dataclasses import dataclass
from datetime import datetime
from enum import Enum
from html.parser import HTMLParser
from urllib.parse import parse_qs, urlsplit
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from requests import RequestException, Response

from edupage_api.exceptions import (
    AlreadyReservedException,
    ConsultationClosedException,
    ConsultationException,
    ConsultationSlotNotFoundException,
    ConsultationSlotTakenException,
    ExpiredSessionException,
    MissingDataException,
    RequestError,
    ReservationNotFoundException,
    UncertainReservationException,
)
from edupage_api.module import EdupageModule, Module, ModuleHelper
from edupage_api.people import EduTeacher, People, UnknownTeacher


class ConsultationSlotStatus(str, Enum):
    TEMPORARILY_RESERVED = "unconfirmed"
    RESERVED = "confirmed"
    FREE = "free"


@dataclass
class Consultation:
    consultation_id: str
    teacher: EduTeacher | UnknownTeacher
    starts_at: datetime | None
    ends_at: datetime | None
    slot_minutes: int
    booking_opens_at: datetime | None
    booking_closes_at: datetime | None
    note: str | None
    teaches_student: bool | None


@dataclass
class ConsultationReservation:
    consultation_id: str
    starts_at: datetime
    visit_id: str | None
    teacher: EduTeacher | UnknownTeacher | None = None
    slot_minutes: int | None = None
    note: str | None = None

    def cancel(self, edupage: EdupageModule):
        """Cancel this reservation.

        EduPage cancels all of your reservations in a consultation at once, so this only works
        if this reservation is your only one there.

        Args:
            edupage (EdupageModule): `Edupage` object.

        Raises:
            ReservationNotFoundException: This isn't your only reservation in the consultation. Nothing was cancelled.
            ConsultationException: EduPage rejected the cancellation.
            UncertainReservationException: The reservation may or may not be cancelled, check EduPage before trying again.
            ExpiredSessionException: Your session has expired, log in again. Nothing was cancelled.
            MissingDataException: EduPage returned an unexpected page. Nothing was cancelled.
            RequestError: EduPage returned an error. Nothing was cancelled.
        """
        Consultations(edupage).cancel_reservation(self)


@dataclass
class ConsultationOverview:
    consultations: list[Consultation]
    reservations: list[ConsultationReservation]


@dataclass
class ConsultationSlot:
    consultation_id: str
    starts_at: datetime

    # EduPage identifies a slot by the timestamp of its start
    timestamp: int

    status: ConsultationSlotStatus | None
    is_own: bool
    visit_id: str | None
    expires_at: datetime | None
    is_closed: bool

    def book(self, edupage: EdupageModule) -> ConsultationReservation:
        """Book this slot. The current state of the slot is checked first.

        Args:
            edupage (EdupageModule): `Edupage` object.

        Returns:
            ConsultationReservation: The confirmed reservation.

        Raises:
            AlreadyReservedException: You already have a reservation in this consultation.
            ConsultationSlotNotFoundException: The slot doesn't exist anymore.
            ConsultationSlotTakenException: The slot isn't free.
            ConsultationClosedException: The slot is closed or in the past.
            ConsultationException: EduPage rejected the booking.
            UncertainReservationException: The slot may or may not be booked, check EduPage before trying again.
                If EduPage has already created the reservation, its id is in `visit_id`.
            ExpiredSessionException: Your session has expired, log in again. Nothing was booked.
            MissingDataException: EduPage returned an unexpected page. Nothing was booked.
            RequestError: EduPage returned an error. Nothing was booked.
        """
        return Consultations(edupage).book_slot(self)


class SlotParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.slots = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]):
        attributes = dict(attrs)
        class_attr = attributes.get("class")

        if not class_attr or not attributes.get("data-cas"):
            return

        if "timeframe" in class_attr.split():
            self.slots.append(attributes)


class Consultations(Module):
    def __get_page(self, params: dict) -> str:
        request_url = f"https://{self.edupage.subdomain}.edupage.org/calendar/"
        response = self.edupage.session.post(request_url, params=params)

        ModuleHelper.assert_successful_response(response)
        return response.text

    def __get_teachers_by_id(self) -> dict[int, EduTeacher]:
        teachers = People(self.edupage).get_teachers()
        if teachers is None:
            return {}

        return {
            teacher.person_id: teacher for teacher in teachers if teacher is not None
        }

    def __parse_consultation(
        self,
        consultation: dict,
        teachers: dict[int, EduTeacher],
        taught_subjects: dict | list | None,
    ) -> Consultation:
        teacher_id_str = str(consultation["ucitelid"])
        names = [consultation.get("p_meno"), consultation.get("p_priezvisko")]
        teacher_name = " ".join(name for name in names if name)

        teaches_student = None
        if taught_subjects is not None:
            teaches_student = teacher_id_str in taught_subjects

        return Consultation(
            str(consultation["konzultaciaid"]),
            teachers.get(int(teacher_id_str), UnknownTeacher(teacher_name)),
            ModuleHelper.parse_datetime(consultation.get("cas_od")),
            ModuleHelper.parse_datetime(consultation.get("cas_do")),
            int(consultation["timeframe"]),
            ModuleHelper.parse_datetime(consultation.get("prihlasovanie_odkedy")),
            ModuleHelper.parse_datetime(consultation.get("prihlasovanie_dokedy")),
            consultation.get("poznamka"),
            teaches_student,
        )

    def __parse_consultations(
        self, data: dict, teachers: dict[int, EduTeacher]
    ) -> list[Consultation]:
        consultations_by_day = data.get("hodinyVsetci")

        # EduPage serialises empty objects as []
        if consultations_by_day == []:
            return []

        if not isinstance(consultations_by_day, dict):
            raise MissingDataException("EduPage didn't return any consultations.")

        consultations = []
        for day in consultations_by_day.values():
            day_consultations = day.values() if isinstance(day, dict) else day

            for consultation in day_consultations:
                consultations.append(
                    self.__parse_consultation(consultation, teachers, data.get("coUci"))
                )

        return consultations

    def __parse_reservation_teacher(
        self, reservation: dict, teachers: dict[int, EduTeacher]
    ) -> EduTeacher | UnknownTeacher | None:
        teacher_id = reservation.get("ucitelid")
        if teacher_id and int(teacher_id) in teachers:
            return teachers[int(teacher_id)]

        teacher_name = reservation.get("teacher_name")
        return UnknownTeacher(teacher_name) if teacher_name else None

    def __parse_reservation(
        self, reservation: dict, teachers: dict[int, EduTeacher]
    ) -> ConsultationReservation:
        starts_at = ModuleHelper.parse_datetime(
            reservation.get("cas_odkedy") or reservation.get("cas_rezervacie")
        )
        if starts_at is None:
            raise MissingDataException(
                "EduPage didn't return the start of a reservation."
            )

        visit_id = reservation.get("visitid")
        slot_minutes = reservation.get("timeframe")

        return ConsultationReservation(
            str(reservation["konzultaciaid"]),
            starts_at,
            str(visit_id) if visit_id else None,
            self.__parse_reservation_teacher(reservation, teachers),
            int(slot_minutes) if slot_minutes else None,
            reservation.get("poznamka"),
        )

    def __parse_reservations(
        self, data: dict, teachers: dict[int, EduTeacher]
    ) -> list[ConsultationReservation]:
        if "rezervacie" not in data and "rezervacieMoje" not in data:
            raise MissingDataException("EduPage didn't return your reservations.")

        # The same reservation can be in both lists
        reservations = {}
        for key in ("rezervacie", "rezervacieMoje"):
            if not data.get(key):
                continue

            for reservation_data in data[key]:
                reservation = self.__parse_reservation(reservation_data, teachers)
                reservation_key = (reservation.consultation_id, reservation.starts_at)
                reservations[reservation_key] = reservation

        return list(reservations.values())

    def __parse_school_timezone(self, page: str) -> ZoneInfo | None:
        try:
            timezone_name = page.split('"timezone":"', 1)[1].split('"', 1)[0]
            return ZoneInfo(timezone_name.replace("\\/", "/"))
        except (IndexError, ValueError, ZoneInfoNotFoundError):
            return None

    def __get_school_timezone(self) -> ZoneInfo:
        # Edupage includes the timezone only in pages requested with GET
        request_url = f"https://{self.edupage.subdomain}.edupage.org/calendar/"
        response = self.edupage.session.get(
            request_url, params={"cmd": "KonzultacneHodinyScheduler"}
        )
        ModuleHelper.assert_successful_response(response)

        school_timezone = self.__parse_school_timezone(response.text)
        if school_timezone is None:
            raise MissingDataException("EduPage didn't return the school's timezone.")

        return school_timezone

    def __parse_slot(self, slot: dict, school_timezone: ZoneInfo) -> ConsultationSlot:
        timestamp = int(slot["data-cas"])
        starts_at = datetime.fromtimestamp(timestamp, school_timezone)

        classes = slot["class"].split()
        status = next(
            (status for status in ConsultationSlotStatus if status.value in classes),
            None,
        )

        return ConsultationSlot(
            slot["data-konzultaciaid"],
            starts_at.replace(tzinfo=None),
            timestamp,
            status,
            "moje" in classes,
            slot.get("data-visitid") or None,
            ModuleHelper.parse_datetime(slot.get("data-platnost")),
            "closed" in classes,
        )

    def __parse_slots(self, html: str, consultation_id: str) -> list[ConsultationSlot]:
        parser = SlotParser()
        parser.feed(html)

        slots = [
            slot
            for slot in parser.slots
            if slot.get("data-konzultaciaid") == consultation_id
        ]
        if not slots:
            return []

        school_timezone = self.__get_school_timezone()
        return [self.__parse_slot(slot, school_timezone) for slot in slots]

    def __get_slots_page(self, consultation_id: str) -> str:
        page = self.__get_page(
            {
                "cmd": "KonzultacneHodinyVisit",
                "konzultaciaids": consultation_id,
                "asDialog": "1",
            }
        )

        if "konzultacieVDni" not in page:
            raise MissingDataException("EduPage didn't return the consultation.")

        return page

    def __get_current_slot(self, slot: ConsultationSlot) -> ConsultationSlot | None:
        page = self.__get_slots_page(slot.consultation_id)
        return self.__find_slot(slot, self.__parse_slots(page, slot.consultation_id))

    def __find_slot(
        self, slot: ConsultationSlot, slots: list[ConsultationSlot]
    ) -> ConsultationSlot | None:
        return next((s for s in slots if s.timestamp == slot.timestamp), None)

    def __assert_bookable(
        self, slot: ConsultationSlot, current_slots: list[ConsultationSlot]
    ):
        if any(current_slot.is_own for current_slot in current_slots):
            raise AlreadyReservedException(
                "You already have a reservation in this consultation."
            )

        current_slot = self.__find_slot(slot, current_slots)
        if current_slot is None:
            raise ConsultationSlotNotFoundException("The slot doesn't exist anymore.")

        if current_slot.status != ConsultationSlotStatus.FREE:
            raise ConsultationSlotTakenException("The slot isn't free.")

        if current_slot.is_closed:
            raise ConsultationClosedException("The slot is closed.")

    def __parse_form_id(self, page: str) -> str:
        # The page's script books a slot like this:
        # $j.post('\/calendar\/?jwid=<FORM_ID>\u0026asDialog=1&akcia=rezervuj', ...)
        before_action, _, after_action = page.partition("&akcia=rezervuj'")
        form_url = before_action.rpartition("$j.post('")[2].replace("\\u0026", "&")
        form_params = parse_qs(urlsplit(form_url).query)

        if not after_action or "jwid" not in form_params:
            raise MissingDataException("EduPage didn't return a form id.")

        return form_params["jwid"][0]

    def __write(
        self, action: str, form_id: str, data: dict, visit_id: str | None = None
    ) -> Response:
        request_url = f"https://{self.edupage.subdomain}.edupage.org/calendar/"
        params = {
            "cmd": "KonzultacneHodinyVisit",
            "jwid": form_id,
            "asDialog": "1",
            "akcia": action,
        }

        try:
            response = self.edupage.session.post(request_url, params=params, data=data)
            ModuleHelper.assert_successful_response(response)
        except (RequestException, RequestError) as e:
            raise UncertainReservationException(
                f"EduPage may or may not have processed the request: {e}", visit_id
            )

        return response

    def __assert_not_rejected(self, response: Response):
        try:
            data = response.json()
        except ValueError:
            return

        if isinstance(data, dict) and data.get("status", "ok") != "ok":
            raise ConsultationException(f"EduPage rejected the request: {data}")

    def __parse_write_response(self, response: Response) -> dict:
        self.__assert_not_rejected(response)

        try:
            data = response.json()
        except ValueError:
            data = None

        if not isinstance(data, dict) or "status" not in data:
            raise UncertainReservationException("EduPage's response wasn't recognized.")

        return data

    def __hold_slot(self, slot: ConsultationSlot, form_id: str) -> str:
        data = {"konzultaciaid": slot.consultation_id, "cas": str(slot.timestamp)}
        response = self.__parse_write_response(self.__write("rezervuj", form_id, data))

        visit = response.get("data")
        if not isinstance(visit, dict) or not visit.get("visitid"):
            raise UncertainReservationException("EduPage didn't return a visit id.")

        return str(visit["visitid"])

    def __is_booked(self, slot: ConsultationSlot, visit_id: str) -> bool:
        current_slot = self.__get_current_slot(slot)

        return (
            current_slot is not None
            and current_slot.is_own
            and current_slot.visit_id == visit_id
            and current_slot.status == ConsultationSlotStatus.RESERVED
        )

    def __is_cancelled(self, slot: ConsultationSlot) -> bool:
        current_slot = self.__get_current_slot(slot)

        # A missing slot doesn't prove that the reservation was cancelled
        return current_slot is not None and not current_slot.is_own

    @ModuleHelper.logged_in
    def get_consultations(self) -> ConsultationOverview:
        page = self.__get_page({"cmd": "KonzultacneHodinyScheduler"})
        data = ModuleHelper.parse_widget_data(page, "konzultacneHodinyScheduler2")
        teachers = self.__get_teachers_by_id()

        return ConsultationOverview(
            self.__parse_consultations(data, teachers),
            self.__parse_reservations(data, teachers),
        )

    @ModuleHelper.logged_in
    def get_consultation_slots(
        self, consultation: Consultation | str
    ) -> list[ConsultationSlot]:
        consultation_id = (
            consultation.consultation_id
            if isinstance(consultation, Consultation)
            else consultation
        )

        return self.__parse_slots(self.__get_slots_page(consultation_id), consultation_id)

    @ModuleHelper.logged_in
    def book_slot(self, slot: ConsultationSlot) -> ConsultationReservation:
        if slot.timestamp <= time.time():
            raise ConsultationClosedException("The slot is in the past.")

        page = self.__get_slots_page(slot.consultation_id)
        current_slots = self.__parse_slots(page, slot.consultation_id)
        self.__assert_bookable(slot, current_slots)

        form_id = self.__parse_form_id(page)
        visit_id = self.__hold_slot(slot, form_id)

        try:
            self.__parse_write_response(
                self.__write("confirm", form_id, {"visitids": visit_id})
            )
            is_booked = self.__is_booked(slot, visit_id)
        except (
            ConsultationException,
            ExpiredSessionException,
            MissingDataException,
            RequestError,
            RequestException,
            ValueError,
        ) as e:
            raise UncertainReservationException(
                f"The slot is held, but it may not be confirmed: {e}", visit_id
            )

        if not is_booked:
            raise UncertainReservationException(
                "The slot is held, but EduPage doesn't show it as booked.", visit_id
            )

        return ConsultationReservation(slot.consultation_id, slot.starts_at, visit_id)

    @ModuleHelper.logged_in
    def cancel_reservation(self, reservation: ConsultationReservation):
        consultation_id = reservation.consultation_id
        visit_id = reservation.visit_id

        page = self.__get_slots_page(consultation_id)
        own_slots = [
            slot for slot in self.__parse_slots(page, consultation_id) if slot.is_own
        ]

        # EduPage cancels by consultation, not by reservation
        if visit_id is None or [slot.visit_id for slot in own_slots] != [visit_id]:
            raise ReservationNotFoundException(
                "This isn't your only reservation in the consultation."
            )

        form_id = self.__parse_form_id(page)
        response = self.__write(
            "zrus", form_id, {"konzultaciaid": consultation_id}, visit_id
        )
        self.__assert_not_rejected(response)

        try:
            is_cancelled = self.__is_cancelled(own_slots[0])
        except (
            ExpiredSessionException,
            MissingDataException,
            RequestError,
            RequestException,
            ValueError,
        ) as e:
            raise UncertainReservationException(
                f"The reservation may not be cancelled: {e}", visit_id
            )

        if not is_cancelled:
            raise UncertainReservationException(
                "EduPage doesn't show the reservation as cancelled.", visit_id
            )
