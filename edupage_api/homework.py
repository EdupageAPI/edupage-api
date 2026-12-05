from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from enum import Enum

from edupage_api.module import Module, ModuleHelper
from edupage_api.people import EduTeacher, People
from edupage_api.subjects import Subject, Subjects
from edupage_api.timetables import Timetables


class HomeworkCategory(str, Enum):
    HOMEWORK = "hw"
    EXAM = "exam"
    PROJECT = "project"
    TEST = "test"
    LESSON = "present"

    @classmethod
    def from_type_id(cls, type_id: str) -> HomeworkCategory | None:
        # Homeworks.getHomeworkTypy in /exam/pics/js/utilsExam.js
        match type_id:
            case "hw" | "etesthw":
                return cls.HOMEWORK
            case "bexam" | "exam" | "sexam" | "oexam" | "rexam" | "testing":
                return cls.EXAM
            case "pexam" | "projekt":
                return cls.PROJECT
            case "test" | "etest" | "etestprint":
                return cls.TEST
            case "etestlesson" | "lekcia":
                return cls.LESSON
            case _:
                return None


@dataclass
class HomeworkType:
    """The type of an `EduHomework`. `name` and `category` are two views of `id`.

    Attributes:
        id (str): Edupage's type id, e.g. `"hw"`, `"sexam"`, or a school's own
            event type id. `"etesthw|hw"` is an eTest assigned as homework:
            the part after `|` decides the category.
        name (str | None): The school's label for the type, e.g. "Krátka písomka".
    """

    id: str
    name: str | None

    @property
    def category(self) -> HomeworkCategory | None:
        """The category of a built-in type, `None` for types a school defined."""
        kind, _, override = self.id.partition("|")

        category = HomeworkCategory.from_type_id(override)

        return category or HomeworkCategory.from_type_id(kind)


@dataclass
class EduHomework:
    homework_id: str
    type: HomeworkType

    name: str | None
    details: str | None

    subject: Subject | None
    teacher: EduTeacher | None
    course_name: str | None

    date_from: date
    # None when the homework is due on the next lesson and Edupage has no date for it
    date_to: date | None
    due_next_lesson: bool
    created: datetime

    groups: list[str]
    test_id: int | None


class Homework(Module):
    def __get_homework_data(self, date_from: date | None, date_to: date | None) -> dict:
        timetables = Timetables(self.edupage)
        school_year_start, school_year_end = timetables.get_school_year_range()

        # Always send both dates:
        # Edupage reuses the session's range if we don't send anything.
        params = {
            "datefrom": (date_from or school_year_start).isoformat(),
            "dateto": (date_to or school_year_end).isoformat(),
        }

        url = f"https://{self.edupage.subdomain}.edupage.org/exam/"
        html = self.edupage.session.get(url, params=params).content.decode()

        return ModuleHelper.parse_inline_json(html, ".homeworklist(")

    @staticmethod
    def __empty_to_none(value: str | None) -> str | None:
        return None if value == "" else value

    def __parse_homework(self, data: dict) -> EduHomework:
        groups = data.get("groupnames")
        date_to = data.get("dateto")
        homework_type = data.get("et") or {}
        teacher_id = (data.get("userid") or "").removeprefix("Ucitel")

        return EduHomework(
            homework_id=data["homeworkid"],
            type=HomeworkType(id=data["typ"], name=homework_type.get("name")),
            name=data.get("name"),
            details=Homework.__empty_to_none(data.get("details")),
            subject=Subjects(self.edupage).get_subject(data.get("predmetid")),
            teacher=People(self.edupage).get_teacher(teacher_id),
            course_name=Homework.__empty_to_none(data.get("kurz_meno")),
            # The dates are sometimes "YYYY-MM-DD HH:MM:SS"
            date_from=date.fromisoformat(data["datefrom"][:10]),
            date_to=date.fromisoformat(date_to[:10]) if date_to else None,
            due_next_lesson=not date_to or bool(data.get("nextlesson")),
            created=datetime.fromisoformat(data["datecreated"]),
            groups=groups if isinstance(groups, list) else [],
            test_id=data.get("testid"),
        )

    @ModuleHelper.logged_in
    def get_homework(
        self, date_from: date | None = None, date_to: date | None = None
    ) -> list[EduHomework]:
        homeworks = self.__get_homework_data(date_from, date_to).get("homeworks", [])

        result = []
        for homework in homeworks:
            if homework.get("stav") == "d":
                continue

            try:
                result.append(self.__parse_homework(homework))
            except (KeyError, TypeError, ValueError, AttributeError):
                continue

        return result
