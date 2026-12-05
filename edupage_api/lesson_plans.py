"""Read-only access to daily lesson content and assigned subject plans."""

import json
import logging
import re
from collections import Counter
from datetime import date, timedelta
from html import unescape
from urllib.parse import urlsplit

from edupage_api._lesson_plan_parser import (
    MAX_PLANS,
    LessonPlan,
    PlanAttachment,
    SubjectPlan,
    SubjectPlanTopic,
    _course_classes,
    _id_shape,
    parse_lessons,
    parse_subject_plan,
    widget_data,
)
from edupage_api.exceptions import NotParentException, PlanDataError
from edupage_api.module import Module, ModuleHelper
from edupage_api.people import EduAccount

__all__ = [
    "LessonPlans",
    "LessonPlan",
    "PlanAttachment",
    "SubjectPlan",
    "SubjectPlanTopic",
]

_LOGGER = logging.getLogger(__name__)


class LessonPlans(Module):
    """Daily classbook and assigned course plans for an authorized child."""

    def __select_child(self, child: EduAccount | int) -> int:
        child_id = int(getattr(child, "person_id", child))
        try:
            self.edupage.switch_to_child(child_id)
        except NotParentException:
            if self.edupage.get_user_id() not in (
                f"Student{child_id}",
                f"StudentOnly{child_id}",
            ):
                raise PlanDataError("Account does not match requested child") from None
        return child_id

    def __get(self, path: str, **kwargs) -> str:
        response = self.edupage.session.get(
            f"https://{self.edupage.subdomain}.edupage.org{path}", **kwargs
        )
        response.raise_for_status()
        if len(response.text) > 8_000_000:
            raise PlanDataError("Plan source response limit exceeded")
        if urlsplit(response.url).path.rstrip("/").startswith("/login"):
            raise PlanDataError("Plan source unavailable")
        return response.text

    def __read_range(
        self,
        child_id: int,
        token: tuple[str, str],
        first: date,
        last: date,
    ) -> dict:
        response = self.edupage.session.post(
            f"https://{self.edupage.subdomain}.edupage.org/gcall",
            data={
                "gpid": token[0],
                "gsh": unescape(token[1]),
                "action": "loadData",
                "user": f"Student{child_id}",
                "changes": "{}",
                "date": first.isoformat(),
                "dateto": last.isoformat(),
                "_LJSL": "4096",
            },
        )
        response.raise_for_status()
        if len(response.text) > 8_000_000:
            raise PlanDataError("Daily plan response limit exceeded")
        marker = f'"Student{child_id}",'
        index = response.text.find(marker)
        if index < 0:
            raise PlanDataError("Daily plan child response unavailable")
        try:
            data, _ = json.JSONDecoder().raw_decode(
                response.text[index + len(marker) :].lstrip()
            )
        except ValueError:
            raise PlanDataError("Invalid daily plan response") from None
        if not isinstance(data, dict) or not isinstance(data.get("dates"), dict):
            raise PlanDataError("Invalid daily plan date map")
        return data

    @ModuleHelper.logged_in
    def get_lesson_plans(
        self,
        child: EduAccount | int,
        date_from: date,
        date_to: date,
    ) -> list[LessonPlan]:
        """Read up to 32 days of lessons in the selected child's classbook."""
        if (
            not isinstance(date_from, date)
            or not isinstance(date_to, date)
            or not 0 <= (date_to - date_from).days <= 31
        ):
            raise ValueError("Lesson plan range must be 0 to 31 days")
        child_id = self.__select_child(child)
        html = self.__get("/dashboard/eb.php", params={"mode": "ttday"})
        # The classbook's server-issued gadget token, not the surrounding
        # DashboardDiv gadget or an assumed increment of its ID.
        token = re.search(
            r'_gclass="DashboardClassbook";[^;]*?_gparam="gpid=([^&"]+)&gsh=([^"&]+)',
            html,
        )
        if not token:
            raise PlanDataError("Daily plan token unavailable")

        data = self.__read_range(child_id, token.groups(), date_from, date_to)
        expected = {
            (date_from + timedelta(days=n)).isoformat()
            for n in range((date_to - date_from).days + 1)
        }
        missing = expected - data["dates"].keys()
        _LOGGER.debug(
            "Daily plan coverage requested_days=%d returned_days=%d missing_days=%d child_id_format=%s",
            len(expected),
            len(data["dates"]),
            len(missing),
            _id_shape(child_id),
        )
        fallback_requests = 0
        while missing:
            requested = min(missing)
            day = date.fromisoformat(requested)
            extra = self.__read_range(child_id, token.groups(), day, day)
            fallback_requests += 1
            if requested not in extra["dates"]:
                _LOGGER.debug(
                    "Daily plan fallback did not cover requested day returned_days=%d",
                    len(extra["dates"]),
                )
                raise PlanDataError(
                    "Daily plan response did not cover the requested day"
                )
            # Reuse only bounded requested dates; do not retain adjacent pupils'
            # records/directories from any response.
            data["dates"].update(
                {k: v for k, v in extra["dates"].items() if k in expected}
            )
            for key in ("dbi", "db"):
                if isinstance(extra.get(key), dict):
                    directory = data.setdefault(key, {})
                    for table in ("subjects", "teachers"):
                        if isinstance(extra[key].get(table), dict):
                            directory.setdefault(table, {}).update(extra[key][table])
            missing = expected - data["dates"].keys()
        _LOGGER.debug(
            "Daily plan coverage complete requested_days=%d fallback_requests=%d",
            len(expected),
            fallback_requests,
        )
        return parse_lessons(
            data,
            child_id,
            date_from,
            date_to,
            f"https://{self.edupage.subdomain}.edupage.org/",
            (self.edupage.data or {}).get("dbi", {}),
        )

    @ModuleHelper.logged_in
    def get_subject_plans(self, child: EduAccount | int) -> list[SubjectPlan]:
        """Read assigned courses; current topics use actual taught dates."""
        child_id = self.__select_child(child)
        html = self.__get("/elearning/", params={"cmd": "PlanBrowser"})
        initial_detail = None
        if ".ecourseStandards(" in html:
            data = widget_data(html, "ecourseStandards")
            subjects = data.get("subjects")
            view = "listing"
        else:
            # The web can retain a selected course in this server session.
            # Its detail bootstrap supplies the same assigned courses, with
            # triedy/predmetid rather than listing edupage_* field names.
            initial_detail = widget_data(html, "etestPlanBrowser")
            courses = initial_detail.get("courses")
            if not isinstance(courses, dict):
                raise PlanDataError("Missing assigned subject courses")
            subjects = []
            for key, course in courses.items():
                if not isinstance(course, dict) or str(course.get("planid")) != str(
                    key
                ):
                    raise PlanDataError("Invalid assigned subject course identity")
                subjects.append({**course, "isPlan": True})
            view = "selected_course"
        _LOGGER.debug("Subject plan source view=%s", view)
        if not isinstance(subjects, list):
            raise PlanDataError("Missing subject plan list")
        candidates = [
            s for s in subjects if isinstance(s, dict) and s.get("isPlan") is True
        ]
        after_assigned = len(candidates)
        candidates = [s for s in candidates if s.get("valid") is not False]
        student = (
            (self.edupage.data or {}).get("dbi", {}).get("students", {}) or {}
        ).get(str(child_id), {})
        # EduAccount.parse currently strips the sign from class_id. Prefer the
        # raw class ID attached to this verified child's bootstrap directory.
        object_class = getattr(child, "class_id", None)
        class_id = (
            student.get("classid")
            if student.get("classid") is not None
            else object_class
        )
        before_class = len(candidates)
        class_shapes = Counter(
            _id_shape(v) for row in candidates for v in _course_classes(row)
        )
        if class_id is not None:
            candidates = [
                s for s in candidates if str(class_id) in map(str, _course_classes(s))
            ]
        after_class = len(candidates)
        year = ((self.edupage.data or {}).get("dp") or {}).get("year")
        if year is not None:
            candidates = [s for s in candidates if str(s.get("rok", year)) == str(year)]
        _LOGGER.debug(
            "Subject plan filters received=%d after_assigned=%d after_valid=%d after_class=%d after_year=%d object_class_format=%s raw_class_format=%s candidate_class_formats=%s year_format=%s",
            len(subjects),
            after_assigned,
            before_class,
            after_class,
            len(candidates),
            _id_shape(object_class),
            _id_shape(class_id),
            dict(class_shapes),
            type(year).__name__,
        )
        if len(candidates) > MAX_PLANS:
            raise PlanDataError("Subject plan limit exceeded")
        result = []
        for metadata in candidates:
            plan_id = metadata.get("planid")
            if not isinstance(plan_id, (int, str)) or not str(plan_id).isdigit():
                raise PlanDataError("Invalid subject plan identifier")
            if initial_detail is not None and str(initial_detail.get("planid")) == str(
                plan_id
            ):
                detail = initial_detail
            else:
                detail = widget_data(
                    self.__get(
                        "/elearning/",
                        params={"cmd": "PlanBrowser", "planid": str(plan_id)},
                    ),
                    "etestPlanBrowser",
                )
            if str(detail.get("planid")) != str(plan_id):
                raise PlanDataError("Subject plan identity mismatch")
            result.append(parse_subject_plan(detail, metadata))
            if sum(len(plan.topics) for plan in result) > 1200:
                raise PlanDataError("Total subject topic limit exceeded")
        return result
