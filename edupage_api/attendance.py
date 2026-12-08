from __future__ import annotations

import json
import re

from dataclasses import dataclass
from datetime import date, datetime, time
from enum import Enum

from edupage_api.module import Module, ModuleHelper
from edupage_api.people import EduTeacher, People
from edupage_api.subjects import Subject, Subjects
from edupage_api.exceptions import (
    InvalidAttendanceDataException,
    MissingDataException,
    InsufficientPermissionsException,
)


@dataclass
class AttendanceStatDetail:
    count: float
    excused: float
    unexcused: float


@dataclass
class AttendanceStatistic:
    total_lessons_absent: AttendanceStatDetail
    total_late_minutes: AttendanceStatDetail
    total_early_minutes: AttendanceStatDetail

    theory_lessons_total: AttendanceStatDetail
    theory_lessons_absent: AttendanceStatDetail
    theory_late_minutes: AttendanceStatDetail
    theory_early_minutes: AttendanceStatDetail

    training_lessons_total: AttendanceStatDetail
    training_lessons_absent: AttendanceStatDetail
    training_late_minutes: AttendanceStatDetail
    training_early_minutes: AttendanceStatDetail

    late_count: float
    early_count: float
    present_lessons_count: float
    distant_lessons_count: float

    # TODO (in the future): fields: "todo", "error", "sa_dontcount" - what do they mean?


@dataclass
class Arrival:
    date: date
    arrival: datetime | None
    departure: datetime | None


class Presence(str, Enum):
    PRESENT = "P"
    ABSENT = "A"
    LATE = "L"
    LEFT_EARLY = "E"
    NOT_ENTERED = ""

    @classmethod
    def from_code(cls, code: str) -> Presence | None:
        try:
            return cls(code)
        except ValueError:
            return None


class AbsenceCategory(str, Enum):
    EXCUSED_LESSON = "o"
    UNEXCUSED_LESSON = "n"
    # Every other type, e.g. excused and unexcused late arrivals or representing
    # the school. Its name tells what it means.
    OTHER = "i"

    @classmethod
    def from_code(cls, code: str) -> AbsenceCategory | None:
        try:
            return cls(code)
        except ValueError:
            return None


@dataclass
class AbsenceType:
    id: str

    name: str | None
    short: str | None

    color: str | None
    category: AbsenceCategory | None


@dataclass
class LessonAttendance:
    date: date

    period: int | None
    start_time: time | None
    end_time: time | None
    is_whole_day: bool

    presence: Presence | None
    absence_type: AbsenceType | None

    subject: Subject | None
    teachers: list[EduTeacher]

    note: str | None
    excuse_note: str | None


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
    def __parse_object_after(response_html: str, marker: str) -> dict:
        if marker not in response_html:
            return {}

        start = response_html.index("{", response_html.index(marker))
        try:
            data = json.JSONDecoder().raw_decode(response_html, start)[0]
        except ValueError:
            return {}

        return data if isinstance(data, dict) else {}

    @staticmethod
    def __to_dict(value) -> dict:
        # PHP sends arrays with the keys 0, 1, ..., n as JSON lists
        if isinstance(value, list):
            return {str(i): item for i, item in enumerate(value)}

        return value if isinstance(value, dict) else {}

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
        return user_id.replace("Student", "").replace("Ucitel", "").replace("Rodic", "")

    def __get_user_ids(self, user_id: str | None) -> tuple[str, str]:
        own_id = self.edupage.get_user_id()  # pyright: ignore[reportAttributeAccessIssue]
        selected_child_id = self.edupage._selected_child_id

        if user_id is not None:
            target_id = Attendance.__get_user_id_number(user_id)
        elif selected_child_id is not None:
            target_id = str(selected_child_id)
        elif "Rodic" in own_id:
            raise MissingDataException(
                "A parent account has no attendance of its own, "
                "select a child with switch_to_child() first."
            )
        else:
            target_id = Attendance.__get_user_id_number(own_id)

        return Attendance.__get_user_id_number(own_id), target_id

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
        # Some schools don't send "dateStats" at all
        records = Attendance.__normalize_to_dict(attendance_data.get(section, []))
        if target_id in records:
            return Attendance.__normalize_to_dict(records[target_id])

        # A student can be listed in "students" but have no entry in "dateStats"
        # (e.g. no attendance records yet). Return empty statistics for them
        # instead of raising, which is reserved for students missing from the
        # response entirely.
        if section == "dateStats":
            students = Attendance.__normalize_to_dict(attendance_data.get("students"))
            if target_id in students:
                student_records = students[target_id]
                if student_records != [] and not isinstance(student_records, dict):
                    raise InvalidAttendanceDataException(
                        "Unexpected attendance data: expected a mapping."
                    )
                return {}

        raise InsufficientPermissionsException(
            "The requested user's attendance is not available to this account. "
            "On a parent account, select the child with switch_to_child() and "
            "leave out user_id."
        )

    @ModuleHelper.logged_in
    def get_days_with_available_attendance(
        self, user_id: str | None = None
    ) -> list[date]:
        user_id_number, target_user_id_number = self.__get_user_ids(user_id)
        attendance_data = self.__get_attendance_data(user_id_number)

        stats = self.__get_user_data(
            attendance_data, "dateStats", target_user_id_number
        )

        return [datetime.strptime(d, "%Y-%m-%d").date() for d in stats.keys()]

    @staticmethod
    def __parse_arrival_time(day: date, value: str | None) -> datetime | None:
        if value is None:
            return None

        return datetime.combine(day, time.fromisoformat(value))

    @ModuleHelper.logged_in
    def get_arrivals(self, user_id: str | None = None) -> dict[str, Arrival]:
        user_id_number, target_user_id_number = self.__get_user_ids(user_id)

        attendance_data = self.__get_attendance_data(user_id_number)
        detailed_stats = self.__get_user_data(
            attendance_data, "students", target_user_id_number
        )

        arrivals = {}
        for raw_date, arrival_data in detailed_stats.items():
            if not isinstance(arrival_data, dict):
                continue

            if "prichod" not in arrival_data and "odchod" not in arrival_data:
                continue

            try:
                parsed_date = date.fromisoformat(raw_date)
                arrival_time = Attendance.__parse_arrival_time(
                    parsed_date, arrival_data.get("prichod")
                )
                departure_time = Attendance.__parse_arrival_time(
                    parsed_date, arrival_data.get("odchod")
                )
            except (TypeError, ValueError):
                continue

            arrivals[raw_date] = Arrival(parsed_date, arrival_time, departure_time)

        return arrivals

    @ModuleHelper.logged_in
    def get_attendance_statistics(
        self, date: date, user_id: str | None = None
    ) -> AttendanceStatistic:
        user_id_number, target_user_id_number = self.__get_user_ids(user_id)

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

        total_lessons_absent = AttendanceStatDetail(
            count=stats.get("absent"),
            excused=stats.get("excused"),
            unexcused=stats.get("unexcused"),
        )

        total_late_minutes = AttendanceStatDetail(
            count=stats.get("late_minutes"),
            excused=stats.get("late_excused_auto"),
            unexcused=stats.get("late_unexcused_auto"),
        )

        total_early_minutes = AttendanceStatDetail(
            count=stats.get("early_minutes"),
            excused=stats.get("early_excused_auto"),
            unexcused=stats.get("early_unexcused_auto"),
        )

        theory_lessons_total = AttendanceStatDetail(
            count=stats.get("teoria_absent"),
            excused=stats.get("teoria_excused"),
            unexcused=stats.get("teoria_unexcused"),
        )

        theory_lessons_absent = AttendanceStatDetail(
            count=stats.get("teoria_absent_only"),
            excused=stats.get("teoria_absent_excused"),
            unexcused=stats.get("teoria_absent_unexcused"),
        )

        theory_early_minutes = AttendanceStatDetail(
            count=stats.get("teoria_early"),
            excused=stats.get("teoria_early_excused"),
            unexcused=stats.get("teoria_early_unexcused"),
        )

        theory_late_minutes = AttendanceStatDetail(
            count=stats.get("teoria_late"),
            excused=stats.get("teoria_late_excused"),
            unexcused=stats.get("teoria_late_unexcused"),
        )

        training_lessons_total = AttendanceStatDetail(
            count=stats.get("prax_absent"),
            excused=stats.get("prax_excused"),
            unexcused=stats.get("prax_unexcused"),
        )

        training_lessons_absent = AttendanceStatDetail(
            count=stats.get("prax_absent_only"),
            excused=stats.get("prax_absent_excused"),
            unexcused=stats.get("prax_absent_unexcused"),
        )

        training_early_minutes = AttendanceStatDetail(
            count=stats.get("prax_early"),
            excused=stats.get("prax_early_excused"),
            unexcused=stats.get("prax_early_unexcused"),
        )

        training_late_minutes = AttendanceStatDetail(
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
    def __parse_time(value) -> time | None:
        try:
            return time.fromisoformat(value)
        except (TypeError, ValueError):
            return None

    @staticmethod
    def __parse_absence_type(type_id: str, absence_types: dict) -> AbsenceType:
        type_data = absence_types.get(type_id, {})
        if not isinstance(type_data, dict):
            type_data = {}

        return AbsenceType(
            id=type_id,
            name=type_data.get("name"),
            short=type_data.get("short"),
            color=type_data.get("color"),
            category=AbsenceCategory.from_code(type_data.get("et")),
        )

    def __parse_lesson(
        self, lesson_date: date, key: str, record: dict, ttdb: dict, options: dict
    ) -> LessonAttendance:
        period = None
        start_time = None
        end_time = None

        # The key is a period id, a start time ("08-30"), a part of the day ("h1")
        # or "ad" for the whole day, see createStudentRowCells in dochadzka.js
        if key[2:3] == "-":
            start_time = time.fromisoformat(key.replace("-", ":"))
            end_time = Attendance.__parse_time(record.get("endtime"))
        elif key.startswith("h"):
            daypart = Attendance.__to_dict(ttdb.get("dayparts")).get(key, {})
            start_time = Attendance.__parse_time(daypart.get("starttime"))
            end_time = Attendance.__parse_time(daypart.get("endtime"))
        elif key != "ad":
            period = int(key) if key.isdigit() else None
            period_data = Attendance.__to_dict(ttdb.get("periods")).get(key, {})
            start_time = Attendance.__parse_time(period_data.get("starttime"))
            end_time = Attendance.__parse_time(period_data.get("endtime"))

        type_id = Attendance.__empty_to_none(record.get("studentabsent_typeid"))
        absence_type = None
        if type_id is not None:
            # The widget's types also have `et`, which ttdb's types don't
            absence_types = Attendance.__to_dict(options.get("ciselnik0"))
            absence_type = Attendance.__parse_absence_type(str(type_id), absence_types)

        teacher_ids = record.get("teacherids", [])
        if not isinstance(teacher_ids, list):
            teacher_ids = []

        teachers = [
            teacher
            for teacher_id in teacher_ids
            if (teacher := People(self.edupage).get_teacher(teacher_id)) is not None
        ]

        return LessonAttendance(
            date=lesson_date,
            period=period,
            start_time=start_time,
            end_time=end_time,
            is_whole_day=key == "ad",
            presence=Presence.from_code(record.get("presence")),
            absence_type=absence_type,
            subject=Subjects(self.edupage).get_subject(record.get("subjectid")),
            teachers=teachers,
            note=Attendance.__empty_to_none(record.get("note")),
            excuse_note=Attendance.__empty_to_none(record.get("sanote")),
        )

    @ModuleHelper.logged_in
    def get_lesson_attendance(
        self, user_id: str | None = None
    ) -> list[LessonAttendance]:
        user_id_number, target_user_id_number = self.__get_user_ids(user_id)

        response_html = self.__get_attendance_html(user_id_number)
        attendance_data = Attendance.__parse_attendance_data(response_html)
        ttdb = Attendance.__parse_object_after(response_html, "ttdb.fill(")
        options = Attendance.__parse_object_after(response_html, ".options={")

        days = self.__get_user_data(attendance_data, "students", target_user_id_number)

        lessons = []
        for raw_date, day in days.items():
            try:
                lesson_date = date.fromisoformat(raw_date)
            except (TypeError, ValueError):
                continue

            for key, record in Attendance.__to_dict(day).items():
                # Skips the same entries as isSaPeriod in dochadzka.js, e.g. arrival
                # and departure times
                if not isinstance(record, dict) or "presence" not in record:
                    continue
                if key.startswith("a") and key != "ad":
                    continue

                try:
                    lesson = self.__parse_lesson(
                        lesson_date, key, record, ttdb, options
                    )
                except (KeyError, TypeError, ValueError, AttributeError):
                    continue

                lessons.append(lesson)

        return lessons
