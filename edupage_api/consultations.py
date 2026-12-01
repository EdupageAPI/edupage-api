from dataclasses import dataclass
from datetime import datetime, timezone
from urllib.parse import urlencode

from edupage_api.exceptions import MissingDataException
from edupage_api.module import ModuleHelper
from edupage_api.participation import _HTML, ParticipationModule, _bootstrap, _date


@dataclass
class Consultation:
    consultation_id: str
    teacher_id: str
    teacher_name: str
    starts_at: datetime | None
    ends_at: datetime | None
    slot_minutes: int
    booking_opens_at: datetime | None
    booking_closes_at: datetime | None
    note: str = ""
    teaches_student: bool | None = None


@dataclass
class ConsultationReservation:
    consultation_id: str
    starts_at: datetime | None
    visit_id: str | None = None


@dataclass
class ConsultationOverview:
    consultations: list[Consultation]
    reservations: list[ConsultationReservation]


@dataclass
class ConsultationSlot:
    consultation_id: str
    starts_at: datetime
    status: str
    own: bool
    visit_id: str | None = None
    expires_at: datetime | None = None
    closed: bool = False


class Consultations(ParticipationModule):
    @ModuleHelper.logged_in
    def get_consultations(self):
        """Read offered blocks and reservations of the current account."""
        data = _bootstrap(
            self._request("/calendar/?cmd=KonzultacneHodinyScheduler").text,
            "konzultacneHodinyScheduler2",
        )
        consultations_by_day = data.get("hodinyVsetci")
        # EduPage serialises empty objects as []
        if consultations_by_day == []:
            consultations_by_day = {}
        if not isinstance(consultations_by_day, dict):
            raise MissingDataException("EduPage consultation blocks missing")

        taught_by_teacher = data.get("coUci")
        if taught_by_teacher == []:
            taught_by_teacher = {}

        blocks = []
        for rows in consultations_by_day.values():
            if isinstance(rows, dict):
                rows = rows.values()

            for row in rows:
                blocks.append(
                    Consultation(
                        str(row["konzultaciaid"]),
                        str(row["ucitelid"]),
                        " ".join(
                            filter(None, (row.get("p_meno"), row.get("p_priezvisko")))
                        ),
                        _date(row.get("cas_od"), self.timezone),
                        _date(row.get("cas_do"), self.timezone),
                        int(row["timeframe"]),
                        _date(row.get("prihlasovanie_odkedy"), self.timezone),
                        _date(row.get("prihlasovanie_dokedy"), self.timezone),
                        row.get("poznamka") or "",
                        bool(taught_by_teacher.get(str(row["ucitelid"])))
                        if isinstance(taught_by_teacher, dict)
                        else None,
                    )
                )
        if "rezervacie" not in data and "rezervacieMoje" not in data:
            raise MissingDataException("EduPage own reservation list missing")
        bookings = {}
        for row in (data.get("rezervacie") or []) + (data.get("rezervacieMoje") or []):
            booking = ConsultationReservation(
                str(row["konzultaciaid"]),
                _date(
                    row.get("cas_odkedy") or row.get("cas_rezervacie"), self.timezone
                ),
                str(row["visitid"]) if row.get("visitid") else None,
            )
            if booking.starts_at is None:
                raise MissingDataException("EduPage reservation start missing")
            bookings[(booking.consultation_id, booking.starts_at)] = booking
        return ConsultationOverview(blocks, list(bookings.values()))

    @ModuleHelper.logged_in
    def get_consultation_slots(self, consultation_id):
        """Read server-rendered slot states. Never click or reserve a slot."""
        path = "/calendar/?" + urlencode(
            {
                "cmd": "KonzultacneHodinyVisit",
                "konzultaciaids": str(consultation_id),
                "asDialog": "1",
            }
        )
        text = self._request(path).text
        if "konzultacieVDni" not in text:
            raise MissingDataException("EduPage consultation detail missing")
        return self._slots(text, consultation_id)

    def _slots(self, text, consultation_id):
        result = []
        for row in _HTML(text).slots:
            if row.get("data-konzultaciaid") != str(consultation_id):
                continue
            classes = row.get("class", "").split()
            status = (
                "temporary"
                if "unconfirmed" in classes
                else "reserved"
                if "confirmed" in classes
                else "free"
                if "free" in classes
                else "unknown"
            )
            result.append(
                ConsultationSlot(
                    str(consultation_id),
                    datetime.fromtimestamp(int(row["data-cas"]), timezone.utc),
                    status,
                    "moje" in classes,
                    row.get("data-visitid") or None,
                    _date(row.get("data-platnost"), self.timezone),
                    "closed" in classes,
                )
            )
        return result
