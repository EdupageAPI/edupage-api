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
    homework_type: str
    name: str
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
    def __parse_homework(data: dict) -> EduHomework:
        return EduHomework(
            homework_id=data["homeworkid"],
            homework_type=data.get("typ"),
            name=data.get("name"),
            details=data.get("details") or None,
            subject_name=data.get("predmet_meno") or None,
            teacher_name=data.get("ucitel_meno") or None,
            course_name=data.get("kurz_meno") or None,
            # dateto is sometimes "YYYY-MM-DD HH:MM:SS"
            date_from=date.fromisoformat(data["datefrom"][:10]),
            date_to=date.fromisoformat(data["dateto"][:10]),
            created=datetime.fromisoformat(data["datecreated"]),
            groups=data.get("groupnames") or [],
            test_id=data.get("testid"),
        )

    @ModuleHelper.logged_in
    def get_homework(
        self, date_from: date | None = None, date_to: date | None = None
    ) -> list[EduHomework]:
        data = self.__get_homework_data(date_from, date_to)
        return [self.__parse_homework(hw) for hw in data.get("homeworks", [])]
