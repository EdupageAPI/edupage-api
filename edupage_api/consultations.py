from dataclasses import dataclass
from datetime import datetime
from enum import Enum
from html.parser import HTMLParser
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from edupage_api.exceptions import MissingDataException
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
        """Cancel this reservation. It must be your only reservation in the consultation.

        Args:
            edupage (EdupageModule): `Edupage` object.

        Raises:
            UncertainReservationException: The reservation may or may not be cancelled, check Edupage before trying again.
            ConsultationException: The reservation can't be cancelled.
        """
        from edupage_api.consultation_booking import ConsultationBooking

        ConsultationBooking(edupage).cancel_reservation(self)


@dataclass
class ConsultationOverview:
    consultations: list[Consultation]
    reservations: list[ConsultationReservation]


@dataclass
class ConsultationSlot:
    consultation_id: str
    starts_at: datetime
    timestamp: int
    status: ConsultationSlotStatus | None
    is_own: bool
    visit_id: str | None
    expires_at: datetime | None
    is_closed: bool

    def book(self, edupage: EdupageModule) -> ConsultationReservation:
        """Book this slot.

        Args:
            edupage (EdupageModule): `Edupage` object.

        Returns:
            ConsultationReservation: The confirmed reservation.

        Raises:
            UncertainReservationException: The slot may or may not be booked, check Edupage before trying again.
            ConsultationException: The slot can't be booked.

        Notes:
            These subclasses of `ConsultationException` tell you why the slot can't be booked:
            - `AlreadyReservedException`: You already have a reservation in this consultation.
            - `ConsultationSlotNotFoundException`: The slot doesn't exist anymore.
            - `ConsultationSlotTakenException`: The slot isn't free.
            - `ConsultationClosedException`: The slot is closed or in the past.
        """
        from edupage_api.consultation_booking import ConsultationBooking

        return ConsultationBooking(edupage).book_slot(self)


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

        # Edupage serialises empty objects as []
        if consultations_by_day == []:
            return []

        if not isinstance(consultations_by_day, dict):
            raise MissingDataException("Edupage didn't return any consultations.")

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
                "Edupage didn't return the start of a reservation."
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
            raise MissingDataException("Edupage didn't return your reservations.")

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
        request_url = f"https://{self.edupage.subdomain}.edupage.org/calendar/"
        response = self.edupage.session.get(
            request_url, params={"cmd": "KonzultacneHodinyScheduler"}
        )
        ModuleHelper.assert_successful_response(response)

        school_timezone = self.__parse_school_timezone(response.text)
        if school_timezone is None:
            raise MissingDataException("Edupage didn't return the school's timezone.")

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

    def parse_slots(self, html: str, consultation_id: str) -> list[ConsultationSlot]:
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

    def get_slots_page(self, consultation_id: str) -> str:
        page = self.__get_page(
            {
                "cmd": "KonzultacneHodinyVisit",
                "konzultaciaids": consultation_id,
                "asDialog": "1",
            }
        )

        if "konzultacieVDni" not in page:
            raise MissingDataException("Edupage didn't return the consultation.")

        return page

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

        return self.parse_slots(self.get_slots_page(consultation_id), consultation_id)
