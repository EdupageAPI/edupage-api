import json
import unittest
from datetime import date, datetime, time
from types import SimpleNamespace
from unittest.mock import Mock

from edupage_api.attendance import AbsenceCategory, Attendance, Presence
from edupage_api.exceptions import (
    InsufficientPermissionsException,
    InvalidAttendanceDataException,
    MissingDataException,
)


class AttendanceTests(unittest.TestCase):
    def attendance(self, payload, ttdb=None, options=None, dbi=None):
        html = (
            (f"gi3.ttdb.fill({json.dumps(ttdb)});" if ttdb is not None else "")
            + (f"gi3.options={json.dumps(options)};" if options is not None else "")
            + 'ASC.requireAsync("/dashboard/dochadzka.js#initZiak").then'
            '(function(f){return f(gi1,gi2,'
            + json.dumps(payload)
            + ',[-42],true);});'
        )
        self.session = Mock()
        self.session.get.return_value.text = html
        api = SimpleNamespace(
            is_logged_in=True, subdomain="school", session=self.session,
            get_user_id=lambda: "Rodic-7", data={"dbi": dbi or {}},
            _selected_child_id=None,
        )
        return Attendance(api)

    def test_signed_student_id_is_preserved(self):
        api = self.attendance({"students": {"-42": {
            "2026-09-25": {"prichod": "07:56:00", "odchod": "12:34:00"},
        }}})
        result = api.get_arrivals("Student-42")["2026-09-25"]
        self.assertEqual(result.arrival, datetime(2026, 9, 25, 7, 56))
        self.assertEqual(result.departure, datetime(2026, 9, 25, 12, 34))

    def test_empty_child_list_is_a_valid_empty_result(self):
        api = self.attendance({"students": {"42": []}, "dateStats": []})
        self.assertEqual(api.get_arrivals("Student42"), {})
        self.assertEqual(api.get_days_with_available_attendance("Student42"), [])
        with self.assertRaises(MissingDataException):
            api.get_attendance_statistics(date(2026, 9, 25), "Student42")

    def test_empty_statistics_variants_for_known_child(self):
        for stats in ([], {}, {"42": []}, {"42": {}}):
            with self.subTest(stats=stats):
                api = self.attendance({"students": {"42": {}}, "dateStats": stats})
                self.assertEqual(api.get_days_with_available_attendance("42"), [])
                with self.assertRaises(MissingDataException):
                    api.get_attendance_statistics(date(2026, 9, 25), "42")

    def test_unknown_child_is_not_reported_as_empty(self):
        for students in ([], {}, {"99": []}):
            with self.subTest(students=students):
                api = self.attendance({"students": students, "dateStats": []})
                for method, args in (
                    (api.get_arrivals, ("Student42",)),
                    (api.get_days_with_available_attendance, ("Student42",)),
                    (api.get_attendance_statistics, (date(2026, 9, 25), "Student42")),
                ):
                    with self.assertRaises(InsufficientPermissionsException):
                        method(*args)

    def test_nonempty_malformed_sections_are_not_silently_ignored(self):
        for value in ([1], None, "invalid"):
            with self.subTest(value=value):
                api = self.attendance({"students": {"42": value}})
                with self.assertRaises(InvalidAttendanceDataException):
                    api.get_arrivals("42")

    def test_statistics_for_signed_id_and_missing_date(self):
        api = self.attendance({"students": {"-42": {}}, "dateStats": {"-42": {
            "2026-09-25": {"absent": 2, "excused": 2, "unexcused": 0},
        }}})
        self.assertEqual(
            api.get_days_with_available_attendance("Student-42"),
            [date(2026, 9, 25)],
        )
        stats = api.get_attendance_statistics(date(2026, 9, 25), "Student-42")
        self.assertEqual(stats.total_lessons_absent.count, 2)
        self.assertEqual(stats.total_lessons_absent.unexcused, 0)
        with self.assertRaises(MissingDataException):
            api.get_attendance_statistics(date(2026, 9, 24), "Student-42")

    def test_school_without_date_stats(self):
        api = self.attendance({"students": {"42": {
            "2026-10-05": {"16-30": {"presence": "A", "studentabsent_typeid": ""}},
        }}})

        self.assertEqual(api.get_days_with_available_attendance("Student42"), [])
        with self.assertRaises(MissingDataException):
            api.get_attendance_statistics(date(2026, 10, 5), "Student42")

    def test_malformed_arrival_is_skipped(self):
        api = self.attendance({"students": {"42": {
            "2026-10-05": {"prichod": "not a time"},
            "2026-10-06": {"prichod": "07:50:00", "2": {"presence": "A"}},
            "2026-10-07": [],
        }}})

        arrivals = api.get_arrivals("Student42")

        self.assertEqual(list(arrivals), ["2026-10-06"])
        self.assertEqual(arrivals["2026-10-06"].arrival, datetime(2026, 10, 6, 7, 50))
        self.assertIsNone(arrivals["2026-10-06"].departure)

    def test_default_user_id(self):
        api = self.attendance({"students": {"42": {"2026-10-05": {
            "1": {"presence": "A", "studentabsent_typeid": ""},
        }}}})

        with self.assertRaises(MissingDataException):
            api.get_lesson_attendance()

        api.edupage._selected_child_id = 42
        self.assertEqual(len(api.get_lesson_attendance()), 1)

        api.edupage._selected_child_id = None
        api.edupage.get_user_id = lambda: "Student42"
        self.assertEqual(len(api.get_lesson_attendance()), 1)

    TTDB = {
        "periods": [
            {"id": "0", "starttime": "07:05", "endtime": "07:50"},
            {"id": "1", "starttime": "07:55", "endtime": "08:40"},
            {"id": "2", "starttime": "08:50", "endtime": "09:35"},
        ],
        "dayparts": {"h1": {"id": "h1", "starttime": "08:00", "endtime": "12:00"}},
        "studentabsent_types": {"-2": {"id": "-2", "name": "Excused lesson"}},
    }
    OPTIONS = {
        "ciselnik0": {
            "-2": {"name": "Excused lesson", "short": "o", "color": "#CAEED7",
                   "et": "o", "presence": ""},
            "-62": {"name": "Excused late arrival", "short": "on",
                    "color": "#33CC00", "et": "i", "presence": ""},
        },
    }
    DBI = {
        "subjects": {"-11": {"name": "Mathematics", "short": "MAT"}},
        "teachers": {"-5": {"firstname": "Jane", "lastname": "Doe",
                            "classroomid": "", "gender": "F"}},
    }

    def lesson_attendance(self, days):
        api = self.attendance(
            {"students": {"42": days}}, self.TTDB, self.OPTIONS, self.DBI
        )
        return api.get_lesson_attendance("Student42")

    def test_lesson_attendance(self):
        absent, late = self.lesson_attendance({
            "2026-10-05": {
                "2": {"presence": "A", "studentabsent_typeid": "-2", "note": "",
                      "subjectid": "-11", "teacherids": ["-5"],
                      "sa_note_subId": "abc123", "sanote": "Dentist"},
                "1": {"presence": "L", "studentabsent_typeid": "-62",
                      "note": "Bus was late", "subjectid": "-11",
                      "teacherids": ["-5"]},
                "prichod": "07:50:00",
            },
            "2026-10-07": [],
        })

        self.assertEqual(absent.date, date(2026, 10, 5))
        self.assertEqual(absent.period, 2)
        self.assertEqual(absent.start_time, time(8, 50))
        self.assertEqual(absent.end_time, time(9, 35))
        self.assertFalse(absent.is_whole_day)
        self.assertEqual(absent.presence, Presence.ABSENT)
        self.assertEqual(absent.absence_type.name, "Excused lesson")
        self.assertEqual(absent.absence_type.category, AbsenceCategory.EXCUSED_LESSON)
        self.assertEqual(absent.subject.name, "Mathematics")
        self.assertEqual([t.person_id for t in absent.teachers], [-5])
        self.assertIsNone(absent.note)
        self.assertEqual(absent.excuse_note, "Dentist")

        self.assertEqual(late.presence, Presence.LATE)
        self.assertEqual(late.absence_type.short, "on")
        self.assertEqual(late.absence_type.category, AbsenceCategory.OTHER)
        self.assertEqual(late.note, "Bus was late")
        self.assertIsNone(late.excuse_note)

    def test_day_with_consecutive_periods_from_zero_is_a_list(self):
        first, second = self.lesson_attendance({
            "2026-10-05": [
                {"presence": "A", "studentabsent_typeid": "", "subjectid": "-11"},
                {"presence": "", "studentabsent_typeid": "", "subjectid": "-11"},
            ],
        })

        self.assertEqual(first.period, 0)
        self.assertEqual(first.start_time, time(7, 5))
        self.assertEqual(second.period, 1)
        self.assertEqual(second.presence, Presence.NOT_ENTERED)

    def test_time_daypart_and_whole_day_keys(self):
        timed, daypart, whole_day = self.lesson_attendance({
            "2026-10-05": {
                "16-30": {"presence": "A", "studentabsent_typeid": "",
                          "subjectid": "-11", "endtime": "17:15"},
                "h1": {"presence": "E", "studentabsent_typeid": ""},
                "ad": {"presence": "A", "studentabsent_typeid": "",
                       "durationperiods": 8},
                "a1": {"presence": "A", "studentabsent_typeid": ""},
            },
        })

        self.assertIsNone(timed.period)
        self.assertEqual(timed.start_time, time(16, 30))
        self.assertEqual(timed.end_time, time(17, 15))

        self.assertEqual(daypart.presence, Presence.LEFT_EARLY)
        self.assertEqual(daypart.start_time, time(8, 0))
        self.assertEqual(daypart.end_time, time(12, 0))

        self.assertTrue(whole_day.is_whole_day)
        self.assertIsNone(whole_day.period)
        self.assertIsNone(whole_day.start_time)

    def test_unknown_codes_and_ids(self):
        (lesson,) = self.lesson_attendance({"2026-10-05": {
            "1": {"presence": "X", "studentabsent_typeid": "-9",
                  "subjectid": "-99", "teacherids": ["-99"]},
        }})

        self.assertIsNone(lesson.presence)
        self.assertEqual(lesson.absence_type.id, "-9")
        self.assertIsNone(lesson.absence_type.name)
        self.assertIsNone(lesson.absence_type.category)
        self.assertIsNone(lesson.subject)
        self.assertEqual(lesson.teachers, [])

    def test_lesson_attendance_without_page_settings(self):
        api = self.attendance({"students": {"42": {"2026-10-05": {
            "1": {"presence": "A", "studentabsent_typeid": "-2"},
        }}}})

        (lesson,) = api.get_lesson_attendance("Student42")

        self.assertEqual(lesson.period, 1)
        self.assertIsNone(lesson.start_time)
        self.assertEqual(lesson.absence_type.id, "-2")
        self.assertIsNone(lesson.absence_type.category)

    def test_malformed_lesson_record_is_skipped(self):
        (lesson,) = self.lesson_attendance({
            "2026-10-05": {
                "25-99": {"presence": "A", "studentabsent_typeid": ""},
                "2": {"presence": "L", "studentabsent_typeid": ""},
            },
            "2026-10-06": "unexpected",
            "not a date": {"1": {"presence": "A"}},
        })

        self.assertEqual(lesson.period, 2)

    def test_lesson_attendance_for_unknown_student(self):
        api = self.attendance({"students": {"99": {}}})
        with self.assertRaises(InsufficientPermissionsException):
            api.get_lesson_attendance("Student42")


if __name__ == "__main__":
    unittest.main()
