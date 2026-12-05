import json
import re

from dataclasses import dataclass
from datetime import date, datetime, time
from typing import Optional

from edupage_api.module import Module, ModuleHelper
from edupage_api.exceptions import (
    InvalidAttendanceDataException,
    MissingDataException,
    InsufficientPermissionsException,
)


@dataclass
class AttendenceStatDetail:
    count: float
    excused: float
    unexcused: float


@dataclass
class AttendanceStatistic:
    total_lessons_absent: AttendenceStatDetail
    total_late_minutes: AttendenceStatDetail
    total_early_minutes: AttendenceStatDetail

    theory_lessons_total: AttendenceStatDetail
    theory_lessons_absent: AttendenceStatDetail
    theory_late_minutes: AttendenceStatDetail
    theory_early_minutes: AttendenceStatDetail

    training_lessons_total: AttendenceStatDetail
    training_lessons_absent: AttendenceStatDetail
    training_late_minutes: AttendenceStatDetail
    training_early_minutes: AttendenceStatDetail

    late_count: float
    early_count: float
    present_lessons_count: float
    distant_lessons_count: float

    # TODO (in the future): fields: "todo", "error", "sa_dontcount" - what do they mean?


@dataclass
class Arrival:
    date: date
    arrival: Optional[datetime]
    departure: Optional[datetime]


@dataclass
class AbsenceType:
    id: str
    name: str | None
    short: str | None
    color: str | None


@dataclass
class LessonAttendance:
    date: date
    # "3" for a single period, "1-8" for an event spanning several periods
    period: str
    # raw EduPage code, e.g. "A" or "L"
    presence: str | None
    absence_type: AbsenceType | None
    subject_id: str | None
    # set instead of subject_id when the record is an event (school trip, ...)
    event_name: str | None
    teacher_ids: list[str]
    note: str | None
    excuse_note: str | None
    end_time: time | None


class Attendance(Module):
    __RESPONSE_PREFIX_RE = re.compile(r"^\(function\(f\)\{return f\(gi\d+,gi\d+,")

    def __get_attendance_html(self, user_id: str) -> str:
        request_url = f"https://{self.edupage.subdomain}.edupage.org/dashboard/eb.php"
        params = {
            "ebuid": user_id,
            "mode": "attendance",
        }

        return self.edupage.session.get(request_url, params=params).text

    def __get_attendance_data(self, user_id: str):
        return Attendance.__parse_attendance_data(self.__get_attendance_html(user_id))

    @staticmethod
    def __parse_absence_types(response_html: str) -> dict:
        # The absence type codebook is in the page's `ttdb.fill({...})` call
        marker = "ttdb.fill("
        if marker not in response_html:
            return {}
        start = response_html.index("{", response_html.index(marker))
        try:
            data = json.JSONDecoder().raw_decode(response_html, start)[0]
        except ValueError:
            return {}
        types = data.get("studentabsent_types")
        return types if isinstance(types, dict) else {}

    @staticmethod
    def __parse_attendance_data(response_html: str):
        try:
            after_marker = response_html.split(
                'ASC.requireAsync("/dashboard/dochadzka.js#initZiak").then'
            )[1]

            prefix_match = Attendance.__RESPONSE_PREFIX_RE.match(after_marker)
            if prefix_match is None:
                raise IndexError

            # The payload is always followed by `,[<ID>],true);});`
            # the ID of whichever account is currently active in the session
            data = after_marker[prefix_match.end() :].split("],true);});")[0]
            data = data[: data.rindex(",[")]

            return json.loads(data)
        except (IndexError, ValueError):
            raise MissingDataException(
                'Unexpected response from attendance endpoint! (expected string `ASC.requireAsync("/dashboard/dochadzka.js#initZiak").then` to be in the response)'
            )

    @staticmethod
    def __get_user_id_number(user_id: str):
        return (
            user_id.replace("Student", "")
            .replace("Ucitel", "")
            .replace("Rodic", "")
        )

    @staticmethod
    def __normalize_to_dict(value):
        if value == []:
            return {}
        if not isinstance(value, dict):
            raise InvalidAttendanceDataException(
                "Unexpected attendance data: expected a mapping."
            )
        return value

    @staticmethod
    def __get_user_data(attendance_data, section, target_id):
        records = Attendance.__normalize_to_dict(attendance_data.get(section))
        if target_id in records:
            return Attendance.__normalize_to_dict(records[target_id])

        # A student can be listed in "students" but have no entry in "dateStats"
        # (e.g. no attendance records yet). Return empty statistics for them
        # instead of raising, which is reserved for students missing from the
        # response entirely.
        if section == "dateStats":
            students = Attendance.__normalize_to_dict(
                attendance_data.get("students")
            )
            if target_id in students:
                student_records = students[target_id]
                if student_records != [] and not isinstance(student_records, dict):
                    raise InvalidAttendanceDataException(
                        "Unexpected attendance data: expected a mapping."
                    )
                return {}

        raise InsufficientPermissionsException(
            "The requested user's data is not available in the response. "
            "This endpoint always returns data for whichever account is "
            "currently active in the session - if you are on a parent "
            "account, call `Edupage.switch_to_child` first."
        )

    def get_days_with_available_attendance(self, user_id: str) -> list[date]:
        user_id_number = Attendance.__get_user_id_number(
            self.edupage.get_user_id()
        )

        target_user_id_number = Attendance.__get_user_id_number(user_id)
        attendance_data = self.__get_attendance_data(user_id_number)

        stats = self.__get_user_data(
            attendance_data, "dateStats", target_user_id_number
        )

        return [
            datetime.strptime(d, "%Y-%m-%d").date()
            for d in stats.keys()
        ]

    @ModuleHelper.logged_in
    def get_arrivals(self, user_id: str) -> dict[str, Arrival]:
        user_id_number = Attendance.__get_user_id_number(
            self.edupage.get_user_id()  # pyright: ignore[reportAttributeAccessIssue]
        )

        target_user_id_number = Attendance.__get_user_id_number(user_id)

        attendance_data = self.__get_attendance_data(user_id_number)
        detailed_stats = self.__get_user_data(
            attendance_data, "students", target_user_id_number
        )

        arrivals = {}
        for raw_date, arrival_data in detailed_stats.items():
            if "prichod" not in arrival_data and "odchod" not in arrival_data:
                continue

            parsed_date = datetime.strptime(raw_date, "%Y-%m-%d").date()

            arrival_time = (
                datetime.strptime(
                    arrival_data.get("prichod"),
                    "%H:%M:%S",
                ).replace(
                    year=parsed_date.year, month=parsed_date.month, day=parsed_date.day
                )
                if arrival_data.get("prichod") is not None
                else None
            )

            departure_time = (
                datetime.strptime(
                    arrival_data.get("odchod"),
                    "%H:%M:%S",
                ).replace(
                    year=parsed_date.year, month=parsed_date.month, day=parsed_date.day
                )
                if arrival_data.get("odchod") is not None
                else None
            )

            arrivals[raw_date] = Arrival(parsed_date, arrival_time, departure_time)

        return arrivals

    @ModuleHelper.logged_in
    def get_attendance_statistics(self, user_id: str, date: date):
        user_id_number = Attendance.__get_user_id_number(
            self.edupage.get_user_id()  # pyright: ignore[reportAttributeAccessIssue]
        )

        target_user_id_number = Attendance.__get_user_id_number(user_id)

        attendance_data = self.__get_attendance_data(user_id_number)

        user_stats = self.__get_user_data(
            attendance_data, "dateStats", target_user_id_number
        )
        date_key = date.strftime("%Y-%m-%d")
        if date_key not in user_stats:
            raise MissingDataException(
                "No attendance statistics for the requested date."
            )
        stats = self.__normalize_to_dict(user_stats[date_key])

        total_lessons_absent = AttendenceStatDetail(
            count=stats.get("absent"),
            excused=stats.get("excused"),
            unexcused=stats.get("unexcused"),
        )

        total_late_minutes = AttendenceStatDetail(
            count=stats.get("late_minutes"),
            excused=stats.get("late_excused_auto"),
            unexcused=stats.get("late_unexcused_auto"),
        )

        total_early_minutes = AttendenceStatDetail(
            count=stats.get("early_minutes"),
            excused=stats.get("early_excused_auto"),
            unexcused=stats.get("early_unexcused_auto"),
        )

        theory_lessons_total = AttendenceStatDetail(
            count=stats.get("teoria_absent"),
            excused=stats.get("teoria_excused"),
            unexcused=stats.get("teoria_unexcused"),
        )

        theory_lessons_absent = AttendenceStatDetail(
            count=stats.get("teoria_absent_only"),
            excused=stats.get("teoria_absent_excused"),
            unexcused=stats.get("teoria_absent_unexcused"),
        )

        theory_early_minutes = AttendenceStatDetail(
            count=stats.get("teoria_early"),
            excused=stats.get("teoria_early_excused"),
            unexcused=stats.get("teoria_early_unexcused"),
        )

        theory_late_minutes = AttendenceStatDetail(
            count=stats.get("teoria_late"),
            excused=stats.get("teoria_late_excused"),
            unexcused=stats.get("teoria_late_unexcused"),
        )

        training_lessons_total = AttendenceStatDetail(
            count=stats.get("prax_absent"),
            excused=stats.get("prax_excused"),
            unexcused=stats.get("prax_unexcused"),
        )

        training_lessons_absent = AttendenceStatDetail(
            count=stats.get("prax_absent_only"),
            excused=stats.get("prax_absent_excused"),
            unexcused=stats.get("prax_absent_unexcused"),
        )

        training_early_minutes = AttendenceStatDetail(
            count=stats.get("prax_early"),
            excused=stats.get("prax_early_excused"),
            unexcused=stats.get("prax_early_unexcused"),
        )

        training_late_minutes = AttendenceStatDetail(
            count=stats.get("prax_late"),
            excused=stats.get("prax_late_excused"),
            unexcused=stats.get("prax_late_unexcused"),
        )

        return AttendanceStatistic(
            total_lessons_absent,
            total_late_minutes,
            total_early_minutes,
            theory_lessons_total,
            theory_lessons_absent,
            theory_late_minutes,
            theory_early_minutes,
            training_lessons_total,
            training_lessons_absent,
            training_late_minutes,
            training_early_minutes,
            late_count=stats.get("late"),
            early_count=stats.get("early"),
            present_lessons_count=stats.get("present"),
            distant_lessons_count=stats.get("distant"),
        )

    @staticmethod
    def __empty_to_none(value):
        return None if value == "" else value

    @staticmethod
    def __parse_lesson(
        lesson_date: date, period: str, record: dict, absence_types: dict
    ) -> LessonAttendance:
        type_id = Attendance.__empty_to_none(record.get("studentabsent_typeid"))
        absence_type = None
        if type_id is not None:
            type_data = absence_types.get(str(type_id), {})
            if not isinstance(type_data, dict):
                type_data = {}
            absence_type = AbsenceType(
                id=str(type_id),
                name=type_data.get("name"),
                short=type_data.get("short"),
                color=type_data.get("color"),
            )

        # subjectid holds the event name instead of an id for events (school trips, ...)
        subject = Attendance.__empty_to_none(record.get("subjectid"))
        is_subject_id = subject is not None and str(subject).lstrip("-").isdigit()

        teacher_ids = record.get("teacherids", [])
        if not isinstance(teacher_ids, list):
            teacher_ids = []

        end_time = Attendance.__empty_to_none(record.get("endtime"))

        return LessonAttendance(
            date=lesson_date,
            period=period,
            presence=record.get("presence"),
            absence_type=absence_type,
            subject_id=str(subject) if is_subject_id else None,
            event_name=subject if subject is not None and not is_subject_id else None,
            teacher_ids=[str(t) for t in teacher_ids],
            note=Attendance.__empty_to_none(record.get("note")),
            excuse_note=Attendance.__empty_to_none(record.get("sanote")),
            end_time=None if end_time is None else time.fromisoformat(end_time),
        )

    @ModuleHelper.logged_in
    def get_lesson_attendance(self, user_id: str) -> list[LessonAttendance]:
        user_id_number = Attendance.__get_user_id_number(
            self.edupage.get_user_id()  # pyright: ignore[reportAttributeAccessIssue]
        )
        target_user_id_number = Attendance.__get_user_id_number(user_id)

        response_html = self.__get_attendance_html(user_id_number)
        attendance_data = Attendance.__parse_attendance_data(response_html)
        absence_types = Attendance.__parse_absence_types(response_html)

        days = self.__get_user_data(attendance_data, "students", target_user_id_number)

        lessons = []
        for raw_date, day in days.items():
            # A day without records is an empty array instead of an object
            if not isinstance(day, dict):
                continue

            for period, record in day.items():
                # Skips arrival/departure times and standalone excuse notes
                if not isinstance(record, dict) or "presence" not in record:
                    continue

                try:
                    lesson_date = date.fromisoformat(raw_date)
                    lessons.append(
                        Attendance.__parse_lesson(lesson_date, period, record, absence_types)
                    )
                except (TypeError, ValueError):
                    # One malformed record shouldn't hide the others
                    continue

        return lessons
