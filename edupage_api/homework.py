from __future__ import annotations

import base64
from dataclasses import dataclass
from datetime import date, datetime
from urllib.parse import urlencode

from edupage_api.module import Module, ModuleHelper
from edupage_api.timetables import Timetables


@dataclass
class EduHomework:
    homework_id: str
    # "hw", "exam", "sexam", "etesthw|hw", ...
    homework_type: str | None
    name: str | None
    details: str | None
    subject_name: str | None
    teacher_name: str | None
    course_name: str | None
    date_from: date
    date_to: date
    created: datetime
    groups: list[str]
    test_id: int | None


class Homework(Module):
    def __get_homework_data(self, date_from: date | None, date_to: date | None) -> dict:
        # Always send a range: without one EduPage reuses the last range of the session.
        # shortcut: assumes a Sep 1 - Aug 31 school year, pass dates for schools with another turnover
        year = Timetables(self.edupage).get_school_year()
        params = {
            "datefrom": (date_from or date(year, 9, 1)).isoformat(),
            "dateto": (date_to or date(year + 1, 8, 31)).isoformat(),
        }
        # EduPage passes page params as base64 of the query string
        eqa = base64.b64encode(urlencode(params).encode()).decode()
        url = f"https://{self.edupage.subdomain}.edupage.org/exam/?eqa={eqa}"

        html = self.edupage.session.get(url).content.decode()
        return ModuleHelper.parse_inline_json(html, ".homeworklist(")

    @staticmethod
    def __empty_to_none(value: str | None) -> str | None:
        return None if value == "" else value

    @staticmethod
    def __parse_homework(data: dict) -> EduHomework:
        groups = data.get("groupnames", [])

        return EduHomework(
            homework_id=data["homeworkid"],
            homework_type=data.get("typ"),
            name=data.get("name"),
            details=Homework.__empty_to_none(data.get("details")),
            subject_name=Homework.__empty_to_none(data.get("predmet_meno")),
            teacher_name=Homework.__empty_to_none(data.get("ucitel_meno")),
            course_name=Homework.__empty_to_none(data.get("kurz_meno")),
            # dateto is sometimes "YYYY-MM-DD HH:MM:SS"
            date_from=date.fromisoformat(data["datefrom"][:10]),
            date_to=date.fromisoformat(data["dateto"][:10]),
            created=datetime.fromisoformat(data["datecreated"]),
            groups=groups if isinstance(groups, list) else [],
            test_id=data.get("testid"),
        )

    @ModuleHelper.logged_in
    def get_homework(
        self, date_from: date | None = None, date_to: date | None = None
    ) -> list[EduHomework]:
        homeworks = self.__get_homework_data(date_from, date_to).get("homeworks", [])
        if not isinstance(homeworks, list):
            return []

        result = []
        for homework in homeworks:
            try:
                result.append(Homework.__parse_homework(homework))
            except (KeyError, TypeError, ValueError):
                # One malformed item shouldn't hide the others
                continue
        return result
