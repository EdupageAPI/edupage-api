import unittest

from edupage_api import Edupage
from edupage_api.timetables import Timetables


def homework_info(title, label="Homework (-> due 5. 11.): "):
    return {"type": "homework", "texts": [{"text": label, "item": {"text": title}}]}


class LessonDetailsTests(unittest.TestCase):
    def parse(self, **fields):
        plan = {
            "type": "lesson",
            "uniperiod": "2",
            "starttime": "08:55",
            "endtime": "09:40",
            "groupnames": [],
            **fields,
        }
        timetable = Timetables(Edupage())._Timetables__parse_timetable([plan])
        return timetable.lessons[0]

    def test_homework_titles(self):
        lesson = self.parse(
            infos=[
                {"type": "", "texts": [{"text": "Teacher: ", "item": {"teacherids": ["-1"]}}]},
                {"type": "wd", "texts": [{"text": "Topic: Fractions"}]},
                homework_info("Workbook page 12\n"),
                homework_info("Read chapter 4\n", label="Homework (<- assigned 3. 11.): "),
            ]
        )

        self.assertEqual(lesson.homework, ["Workbook page 12", "Read chapter 4"])

    def test_no_homework_is_none(self):
        self.assertIsNone(self.parse().homework)
        self.assertIsNone(self.parse(infos=[homework_info("  \n")]).homework)

    def test_malformed_infos_are_ignored(self):
        for infos in (None, "x", [None], [{"type": "homework", "texts": None}],
                      [{"type": "homework", "texts": ["x", {"item": None}]}]):
            with self.subTest(infos=infos):
                self.assertIsNone(self.parse(infos=infos).homework)

    def test_personal_note(self):
        lesson = self.parse(
            fields=[{"fieldid": "snote:-7:2026-11-03:2", "label": "My note", "text": "Bring a ruler"}]
        )

        self.assertEqual(lesson.personal_note, "Bring a ruler")

    def test_empty_or_missing_personal_note_is_none(self):
        for fields in (None, [], [{"fieldid": "snote:-7:2026-11-03:2", "label": "My note", "text": ""}],
                       [{"fieldid": "other", "text": "Not a note"}], [None]):
            with self.subTest(fields=fields):
                self.assertIsNone(self.parse(fields=fields).personal_note)


if __name__ == "__main__":
    unittest.main()
