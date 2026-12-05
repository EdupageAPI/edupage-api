import json
import unittest
from datetime import date, datetime, time
from types import SimpleNamespace
from unittest.mock import Mock

from edupage_api.attendance import Attendance
from edupage_api.exceptions import (
    InsufficientPermissionsException,
    InvalidAttendanceDataException,
    MissingDataException,
)


class AttendanceTests(unittest.TestCase):
    def attendance(self, payload, ttdb=None):
        html = (
            (f"gi3.ttdb.fill({json.dumps(ttdb)});" if ttdb is not None else "")
            + 'ASC.requireAsync("/dashboard/dochadzka.js#initZiak").then'
            '(function(f){return f(gi1,gi2,'
            + json.dumps(payload)
            + ',[-42],true);});'
        )
        self.session = Mock()
        self.session.get.return_value.text = html
        api = SimpleNamespace(
            is_logged_in=True, subdomain="school", session=self.session,
            get_user_id=lambda: "Rodic-7",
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
            api.get_attendance_statistics("Student42", date(2026, 9, 25))

    def test_empty_statistics_variants_for_known_child(self):
        for stats in ([], {}, {"42": []}, {"42": {}}):
            with self.subTest(stats=stats):
                api = self.attendance({"students": {"42": {}}, "dateStats": stats})
                self.assertEqual(api.get_days_with_available_attendance("42"), [])
                with self.assertRaises(MissingDataException):
                    api.get_attendance_statistics("42", date(2026, 9, 25))

    def test_unknown_child_is_not_reported_as_empty(self):
        for students in ([], {}, {"99": []}):
            with self.subTest(students=students):
                api = self.attendance({"students": students, "dateStats": []})
                for method, args in (
                    (api.get_arrivals, ("Student42",)),
                    (api.get_days_with_available_attendance, ("Student42",)),
                    (api.get_attendance_statistics, ("Student42", date(2026, 9, 25))),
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
        stats = api.get_attendance_statistics("Student-42", date(2026, 9, 25))
        self.assertEqual(stats.total_lessons_absent.count, 2)
        self.assertEqual(stats.total_lessons_absent.unexcused, 0)
        with self.assertRaises(MissingDataException):
            api.get_attendance_statistics("Student-42", date(2026, 9, 24))


    def test_lesson_attendance(self):
        ttdb = {
            "teachers": {},
            "studentabsent_types": {
                "-7": {"id": "-7", "name": "Sick", "short": "S", "color": "#ff0000"},
                "-3": {"id": "-3", "name": "School event", "short": "E", "color": "#00ff00"},
            },
        }
        api = self.attendance({"students": {"-42": {
            "2026-10-05": {
                "2": {"presence": "A", "studentabsent_typeid": "-7", "note": "",
                      "subjectid": "-11", "teacherids": ["-5"],
                      "sa_note_subId": "abc123", "sanote": "Dentist"},
                "3": {"presence": "L", "studentabsent_typeid": "", "note": "10 min",
                      "subjectid": "-12", "teacherids": ["-5", "-6"],
                      "sa_note_subId": "", "sanote": ""},
                "abc123": {"sa_note_subId": "abc123", "sanote": "Dentist"},
                "prichod": "07:50:00",
            },
            "2026-10-06": {
                "1-6": {"presence": "A", "studentabsent_typeid": "-3", "note": "",
                        "subjectid": "Museum trip", "teacherids": [],
                        "sa_note_subId": "", "sanote": "", "endtime": "13:30"},
            },
            "2026-10-07": [],
        }}}, ttdb)

        absent, late, trip = api.get_lesson_attendance("Student-42")

        self.assertEqual(absent.date, date(2026, 10, 5))
        self.assertEqual(absent.period, "2")
        self.assertEqual(absent.presence, "A")
        self.assertEqual(absent.absence_type.name, "Sick")
        self.assertEqual(absent.subject_id, "-11")
        self.assertIsNone(absent.event_name)
        self.assertEqual(absent.teacher_ids, ["-5"])
        self.assertIsNone(absent.note)
        self.assertEqual(absent.excuse_note, "Dentist")

        self.assertEqual(late.presence, "L")
        self.assertIsNone(late.absence_type)
        self.assertEqual(late.note, "10 min")

        self.assertEqual(trip.period, "1-6")
        self.assertEqual(trip.absence_type.short, "E")
        self.assertIsNone(trip.subject_id)
        self.assertEqual(trip.event_name, "Museum trip")
        self.assertEqual(trip.end_time, time(13, 30))

    def test_lesson_attendance_without_absence_types(self):
        api = self.attendance({"students": {"42": {"2026-10-05": {
            "4": {"presence": "A", "studentabsent_typeid": "-9", "subjectid": "-1"},
        }}}})

        (lesson,) = api.get_lesson_attendance("Student42")

        self.assertEqual(lesson.absence_type.id, "-9")
        self.assertIsNone(lesson.absence_type.name)

    def test_malformed_lesson_record_is_skipped(self):
        api = self.attendance({"students": {"42": {
            "2026-10-05": {
                "1": {"presence": "A", "studentabsent_typeid": "", "endtime": "not a time"},
                "2": {"presence": "L", "studentabsent_typeid": "", "subjectid": "-1"},
            },
            "2026-10-06": "unexpected",
        }}})

        (lesson,) = api.get_lesson_attendance("Student42")

        self.assertEqual(lesson.period, "2")

    def test_lesson_attendance_for_unknown_student(self):
        api = self.attendance({"students": {"99": {}}})
        with self.assertRaises(InsufficientPermissionsException):
            api.get_lesson_attendance("Student42")

if __name__ == "__main__":
    unittest.main()
