import json
import unittest
from datetime import date, datetime
from unittest.mock import Mock

from edupage_api import Edupage
from edupage_api.exceptions import MissingDataException
from edupage_api.homework import HomeworkCategory, HomeworkType

# Shapes taken from a real /exam/ page, values anonymized.
HOMEWORKS = [
    {
        "homeworkid": "subid:B11D1FCEBC11D11F",
        "userid": "Ucitel-11",
        "predmetid": "-1",
        "name": "Test - present perfect",
        "details": "Units 1-3",
        "dateto": "2026-11-13",
        "datefrom": "2026-11-10",
        "datecreated": "2026-11-10 11:44:56",
        "period": "",
        "timestamp": "2026-11-10 11:44:56",
        "typ": "sexam",
        "nextlesson": None,
        "stav": "o",
        "publish": "exam",
        "time": "",
        "allday": True,
        "et": {
            "name": "Krátka písomka",
            "id": "sexam",
            "color_class": "exam",
            "color": None,
        },
        "groupnames": ["celá třída"],
        "classids": ["-11"],
        "teacherids": ["-11"],
        "predmet_meno": "Anglický jazyk",
        "kurz_meno": None,
        "ucitel_meno": "Jan Novák",
    },
    {
        "homeworkid": "superid:11111",
        "e_superid": 26011,
        "userid": "Ucitel-12",
        "predmetid": "-2",
        "name": "Politický zeměpis",
        "details": None,
        "dateto": "2026-12-04 23:59:59",
        "datefrom": "2026-12-03",
        "datetimeto": "2026-12-04 23:59:59",
        "datecreated": "2026-12-03 12:25:56",
        "period": None,
        "testid": 26226,
        "typ": "etesthw|hw",
        "stav": "o",
        "attachements": None,
        "predmet_meno": "Zeměpis",
        "kurz_meno": "Zeměpis · K4A",
        "ucitel_meno": "Eva Malá",
    },
]


def page(data):
    return f'<script>$j("#jw1_acnt").homeworklist({json.dumps(data)});\r\n}});</script>'


class HomeworkTests(unittest.TestCase):
    def setUp(self):
        self.api = Edupage()
        self.api.is_logged_in = True
        self.api.subdomain = "example"
        self.api.session = Mock()
        self.api.data = {
            "dp": {"year": 2026},
            "dbi": {
                "subjects": {
                    "-1": {"id": "-1", "name": "Anglický jazyk", "short": "ANJ"},
                    "-2": {"id": "-2", "name": "Zeměpis", "short": "Z"},
                },
                "teachers": {
                    "-11": {"firstname": "Jan", "lastname": "Novák", "classroomid": ""},
                    "-12": {"firstname": "Eva", "lastname": "Malá", "classroomid": ""},
                },
            },
        }
        self.api.school_settings = {
            "schoolyear_turnover": "09-01",
            "custom_turnover": [],
        }

    def respond(self, html):
        self.api.session.get.return_value.content = html.encode()

    def test_parses_exam_and_etest(self):
        self.respond(page({"datefrom": "2026-11-04", "homeworks": HOMEWORKS}))

        exam, etest = self.api.get_homework()

        self.assertEqual(exam.homework_id, "subid:B11D1FCEBC11D11F")
        self.assertEqual(exam.type.id, "sexam")
        self.assertEqual(exam.type.name, "Krátka písomka")
        self.assertEqual(exam.type.category, HomeworkCategory.EXAM)
        self.assertEqual(exam.subject.name, "Anglický jazyk")
        self.assertEqual(exam.teacher.name, "Jan Novák")
        self.assertIsNone(exam.course_name)
        self.assertEqual(exam.date_to, date(2026, 11, 13))
        self.assertFalse(exam.due_next_lesson)
        self.assertEqual(exam.created, datetime(2026, 11, 10, 11, 44, 56))
        self.assertEqual(exam.groups, ["celá třída"])
        self.assertIsNone(exam.test_id)

        self.assertEqual(etest.type.category, HomeworkCategory.HOMEWORK)
        self.assertEqual(etest.subject.name, "Zeměpis")
        self.assertEqual(etest.teacher.name, "Eva Malá")
        self.assertIsNone(etest.type.name)
        self.assertEqual(etest.date_to, date(2026, 12, 4))
        self.assertIsNone(etest.details)
        self.assertEqual(etest.groups, [])
        self.assertEqual(etest.test_id, 26226)

    def test_malformed_items_are_skipped(self):
        malformed = [
            {"name": "No id or dates"},
            {**HOMEWORKS[0], "datefrom": None},
            {**HOMEWORKS[0], "datecreated": "not a date"},
        ]
        self.respond(page({"homeworks": [*malformed, HOMEWORKS[1]]}))

        (homework,) = self.api.get_homework()

        self.assertEqual(homework.homework_id, "superid:11111")

    def test_deleted_item_is_skipped(self):
        self.respond(page({"homeworks": [{**HOMEWORKS[0], "stav": "d"}, HOMEWORKS[1]]}))

        (homework,) = self.api.get_homework()

        self.assertEqual(homework.homework_id, "superid:11111")

    def test_homework_due_next_lesson_has_no_date(self):
        self.respond(page({"homeworks": [{**HOMEWORKS[1], "dateto": ""}]}))

        (homework,) = self.api.get_homework()

        self.assertIsNone(homework.date_to)
        self.assertTrue(homework.due_next_lesson)

    def test_unknown_subject_and_teacher_are_none(self):
        self.respond(
            page({"homeworks": [{**HOMEWORKS[0], "predmetid": "", "userid": "Admin1"}]})
        )

        (homework,) = self.api.get_homework()

        self.assertIsNone(homework.subject)
        self.assertIsNone(homework.teacher)

    def test_type_category(self):
        cases = {
            "hw": HomeworkCategory.HOMEWORK,
            "pexam": HomeworkCategory.PROJECT,
            "etest|exam": HomeworkCategory.EXAM,
            "vystupenie_ziakov": None,
        }
        for type_id, category in cases.items():
            with self.subTest(type_id):
                self.assertEqual(HomeworkType(type_id, None).category, category)

    def test_null_groups_become_empty_list(self):
        self.respond(page({"homeworks": [{**HOMEWORKS[0], "groupnames": None}]}))

        (homework,) = self.api.get_homework()

        self.assertEqual(homework.groups, [])

    def sent_request(self):
        call = self.api.session.get.call_args
        self.assertEqual(call.args[0], "https://example.edupage.org/exam/")
        return call.kwargs["params"]

    def test_default_range_is_current_school_year(self):
        self.respond(page({"homeworks": []}))

        self.assertEqual(self.api.get_homework(), [])
        self.assertEqual(
            self.sent_request(), {"datefrom": "2026-09-01", "dateto": "2027-08-31"}
        )

    def test_default_range_uses_school_turnover(self):
        self.api.school_settings = {
            "schoolyear_turnover": "08-15",
            "custom_turnover": {"2027": "2027-09-02"},
        }
        self.respond(page({"homeworks": []}))

        self.api.get_homework()

        self.assertEqual(
            self.sent_request(), {"datefrom": "2026-08-15", "dateto": "2027-09-01"}
        )

    def test_date_range_is_sent(self):
        self.respond(page({"homeworks": []}))

        self.api.get_homework(date(2026, 9, 1), date(2026, 10, 1))

        self.assertEqual(
            self.sent_request(), {"datefrom": "2026-09-01", "dateto": "2026-10-01"}
        )

    def test_missing_widget_raises(self):
        self.respond("<html>login page</html>")

        with self.assertRaises(MissingDataException):
            self.api.get_homework()


if __name__ == "__main__":
    unittest.main()
