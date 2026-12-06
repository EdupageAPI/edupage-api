import json
import unittest
from unittest.mock import Mock

from edupage_api import Edupage, Term


class GradesTestCase(unittest.TestCase):
    def setUp(self):
        self.api = Edupage()
        self.api.is_logged_in = True
        self.api.subdomain = "example"
        self.api.data = {"dbi": {"subjects": {"-5": {"short": "Math"}}, "teachers": {}}}
        self.api.session = Mock()

    def set_grade_data(self, grade_data):
        page = (
            f".znamkyStudentViewer({json.dumps(grade_data)}"
            ");\r\n\t\t});\r\n\t\t</script>"
        )
        self.api.session.get.return_value.content = page.encode()
        self.api.session.post.return_value.content = page.encode()

    def get_grades(self, grade_data):
        self.set_grade_data(grade_data)
        return self.api.get_grades()


class GradeTypeTests(GradesTestCase):
    def get_grade(self, details, data="1", event_id="10"):
        grades = self.get_grades(
            {
                "vsetkyZnamky": [
                    {
                        "udalostid": event_id,
                        "datum": "2026-10-01 08:00:00",
                        "data": data,
                    }
                ],
                "vsetkyUdalosti": {
                    "edupage": {"10": {"p_meno": "Test", "PredmetID": "-5", **details}}
                },
            }
        )

        self.assertEqual(len(grades), 1)
        return grades[0]

    def test_normal_grade(self):
        grade = self.get_grade({"p_typ_udalosti": "1", "p_vaha": "20"})
        self.assertIsNone(grade.max_points)
        self.assertEqual(grade.importance, 1)

    def test_numeric_grade_type(self):
        grade = self.get_grade({"p_typ_udalosti": 1, "p_vaha": 20})
        self.assertIsNone(grade.max_points)
        self.assertEqual(grade.importance, 1)

    def test_percental_grade(self):
        grade = self.get_grade(
            {"p_typ_udalosti": "3", "p_vaha": "20", "p_vaha_body": "100"}, data="80"
        )
        self.assertEqual(grade.max_points, 100)
        self.assertEqual(grade.percent, 80)

    def test_percental_grade_without_max_points(self):
        grade = self.get_grade({"p_typ_udalosti": "3", "p_vaha": "20"}, data="80")
        self.assertIsNone(grade.max_points)
        self.assertIsNone(grade.percent)
        self.assertEqual(grade.importance, 1)

    def test_symbolic_grade(self):
        grade = self.get_grade({"p_typ_udalosti": "4", "p_vaha": "20"}, data="Ú")
        self.assertEqual(grade.grade_n, "Ú")
        self.assertIsNone(grade.max_points)
        self.assertEqual(grade.importance, 1)
        self.assertIsNone(grade.percent)

    def test_unknown_grade_type_without_importance(self):
        grade = self.get_grade({"p_typ_udalosti": "9"}, data="A")
        self.assertIsNone(grade.max_points)
        self.assertIsNone(grade.importance)

    def test_numeric_event_id(self):
        grade = self.get_grade({"p_typ_udalosti": "1", "p_vaha": "20"}, event_id=10)
        self.assertEqual(grade.event_id, 10)
        self.assertEqual(grade.title, "Test")

    def test_grade_without_event_details_is_skipped(self):
        grades = self.get_grades(
            {
                "vsetkyZnamky": [
                    {"udalostid": 11, "datum": "2026-10-01 08:00:00", "data": "1"},
                    {"udalostid": 10, "datum": "2026-10-01 08:00:00", "data": "2"},
                ],
                "vsetkyUdalosti": {
                    "edupage": {
                        "10": {
                            "p_meno": "Test",
                            "PredmetID": "-5",
                            "p_typ_udalosti": "1",
                            "p_vaha": "20",
                        }
                    }
                },
            }
        )
        self.assertEqual([g.event_id for g in grades], [10])


class StandaloneGradeTests(GradesTestCase):
    def standalone_grade(self, event_id=0):
        return {
            "udalostid": event_id,
            "znamkaid": 42,
            "predmetid": -5,
            "ucitelid": -2,
            "datum": "2026-10-01 08:00:00",
            "data": "1 (Great work)",
        }

    def assert_standalone(self, grades):
        self.assertEqual(len(grades), 1)
        self.assertIsNone(grades[0].event_id)
        self.assertEqual(grades[0].grade_id, "42")

    def test_numeric_and_string_event_id(self):
        for event_id in (0, "0"):
            with self.subTest(event_id=event_id):
                self.assert_standalone(
                    self.get_grades(
                        {
                            "vsetkyZnamky": [self.standalone_grade(event_id)],
                            "vsetkyUdalosti": {"edupage": {}},
                        }
                    )
                )

    def test_details_come_from_the_grade(self):
        self.api.data["dbi"]["teachers"]["-2"] = {
            "firstname": "Example",
            "lastname": "Teacher",
            "classroomid": "",
        }
        grade = self.get_grades({"vsetkyZnamky": [self.standalone_grade()]})[0]

        self.assertEqual(grade.subject_id, -5)
        self.assertEqual(grade.subject_name, "Math")
        self.assertEqual(grade.teacher.name, "Example Teacher")
        self.assertEqual(grade.grade_n, 1)
        self.assertEqual(grade.comment, "Great work")
        self.assertIsNone(grade.importance)
        self.assertIsNone(grade.title)

    def test_empty_subject_id_is_skipped(self):
        grade = {**self.standalone_grade(), "predmetid": ""}
        self.assertEqual(self.get_grades({"vsetkyZnamky": [grade]}), [])

    def test_empty_teacher_id(self):
        grade = {**self.standalone_grade(), "ucitelid": ""}
        grades = self.get_grades({"vsetkyZnamky": [grade]})

        self.assert_standalone(grades)
        self.assertIsNone(grades[0].teacher)

    def test_empty_events_serialised_as_array(self):
        for events in ([], {"edupage": []}):
            with self.subTest(events=events):
                self.assert_standalone(
                    self.get_grades(
                        {
                            "vsetkyZnamky": [self.standalone_grade()],
                            "vsetkyUdalosti": events,
                        }
                    )
                )

    def test_standalone_and_event_grades_together(self):
        grades = self.get_grades(
            {
                "vsetkyZnamky": [
                    self.standalone_grade(),
                    {"udalostid": 10, "datum": "2026-10-01 08:00:00", "data": "2"},
                ],
                "vsetkyUdalosti": {
                    "edupage": {"10": {"PredmetID": "-5", "p_typ_udalosti": "4"}}
                },
            }
        )

        self.assertEqual([grade.event_id for grade in grades], [None, 10])

    def test_grades_for_term(self):
        self.set_grade_data({"vsetkyZnamky": [self.standalone_grade()]})
        self.assert_standalone(self.api.get_grades_for_term(2026, Term.FIRST))


if __name__ == "__main__":
    unittest.main()
