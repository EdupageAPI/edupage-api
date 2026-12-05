import base64
import json
import unittest
from datetime import date, datetime
from unittest.mock import Mock

from edupage_api import Edupage
from edupage_api.exceptions import MissingDataException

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
        "et": {"name": "Krátka písomka", "id": "sexam", "color_class": "exam", "color": None},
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
        "userid": "Ucitel-11",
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
        self.api.data = {"dp": {"year": 2026}}

    def respond(self, html):
        self.api.session.get.return_value.content = html.encode()

    def test_parses_exam_and_etest(self):
        self.respond(page({"datefrom": "2026-11-04", "homeworks": HOMEWORKS}))

        exam, etest = self.api.get_homework()

        self.assertEqual(exam.homework_id, "subid:B11D1FCEBC11D11F")
        self.assertEqual(exam.homework_type, "sexam")
        self.assertEqual(exam.subject_name, "Anglický jazyk")
        self.assertEqual(exam.teacher_name, "Jan Novák")
        self.assertIsNone(exam.course_name)
        self.assertEqual(exam.date_to, date(2026, 11, 13))
        self.assertEqual(exam.created, datetime(2026, 11, 10, 11, 44, 56))
        self.assertEqual(exam.groups, ["celá třída"])
        self.assertIsNone(exam.test_id)

        self.assertEqual(etest.date_to, date(2026, 12, 4))
        self.assertIsNone(etest.details)
        self.assertEqual(etest.groups, [])
        self.assertEqual(etest.test_id, 26226)

    def test_malformed_item_is_skipped(self):
        self.respond(page({"homeworks": [{"name": "No id or dates"}, HOMEWORKS[1]]}))

        (homework,) = self.api.get_homework()

        self.assertEqual(homework.homework_id, "superid:11111")

    def test_null_groups_become_empty_list(self):
        self.respond(page({"homeworks": [{**HOMEWORKS[0], "groupnames": None}]}))

        (homework,) = self.api.get_homework()

        self.assertEqual(homework.groups, [])

    def sent_query(self):
        url = self.api.session.get.call_args.args[0]
        self.assertTrue(url.startswith("https://example.edupage.org/exam/?eqa="))
        return base64.b64decode(url.split("?eqa=", 1)[1]).decode()

    def test_default_range_is_current_school_year(self):
        self.respond(page({"homeworks": []}))

        self.assertEqual(self.api.get_homework(), [])
        self.assertEqual(self.sent_query(), "datefrom=2026-09-01&dateto=2027-08-31")

    def test_date_range_is_sent_as_eqa(self):
        self.respond(page({"homeworks": []}))

        self.api.get_homework(date(2026, 9, 1), date(2026, 10, 1))

        self.assertEqual(self.sent_query(), "datefrom=2026-09-01&dateto=2026-10-01")

    def test_missing_widget_raises(self):
        self.respond("<html>login page</html>")

        with self.assertRaises(MissingDataException):
            self.api.get_homework()


if __name__ == "__main__":
    unittest.main()
