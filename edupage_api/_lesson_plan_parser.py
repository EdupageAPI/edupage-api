"""Models and parsers for parent-visible classbook and course plans."""

from __future__ import annotations

import hashlib
import json
import logging
import re
import unicodedata
from collections import Counter
from dataclasses import dataclass
from datetime import date, time
from html import unescape
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit

from edupage_api.exceptions import PlanDataError

_LOGGER = logging.getLogger(__name__)

MAX_LESSONS = 400
MAX_TOPICS = 300
MAX_PLANS = 40
MAX_TEXT = 2000


class _Text(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts = []

    def handle_data(self, data):
        self.parts.append(data)


def text(value: object, limit: int = MAX_TEXT) -> str:
    if not isinstance(value, str):
        return ""
    parser = _Text()
    parser.feed(value[:20000])
    return unescape(" ".join(" ".join(parser.parts).split()))[:limit]


@dataclass(frozen=True)
class PlanAttachment:
    name: str
    url: str


@dataclass(frozen=True)
class LessonPlan:
    uid: str
    date: date
    period: str
    subject_id: str
    subject: str
    teachers: tuple[str, ...]
    topic: str
    note: str
    start_time: time | None
    end_time: time | None
    attachments: tuple[PlanAttachment, ...] = ()


@dataclass(frozen=True)
class SubjectPlanTopic:
    topic_id: str
    title: str
    chapter: str
    period: str | None
    last_taught: date | None
    taught_on: tuple[date, ...]
    done: bool
    current: bool
    current_basis: str | None


@dataclass(frozen=True)
class SubjectPlan:
    plan_id: str
    subject_id: str
    subject: str
    teachers: str
    topics: tuple[SubjectPlanTopic, ...]


def widget_data(html: str, widget: str) -> dict:
    """Decode only a literal JSON argument, never evaluate JavaScript."""
    marker = f".{widget}("
    index = html.find(marker)
    if index < 0:
        _LOGGER.debug(
            "Plan widget missing view=%s",
            widget if widget in ("ecourseStandards", "etestPlanBrowser") else "other",
        )
        raise PlanDataError("Plan source widget unavailable")
    try:
        data, _ = json.JSONDecoder().raw_decode(html[index + len(marker) :].lstrip())
    except (ValueError, TypeError):
        raise PlanDataError("Invalid plan source JSON") from None
    if not isinstance(data, dict):
        raise PlanDataError("Plan source must be an object")
    return data


def _date(value: str | None) -> date | None:
    try:
        return date.fromisoformat(value)
    except (TypeError, ValueError):
        return None


def _time(value: str | None) -> time | None:
    try:
        return time.fromisoformat(value)
    except (TypeError, ValueError):
        return None


def _name(table: dict, key: str) -> str:
    row = table.get(str(key), {}) if isinstance(table, dict) else {}
    return text(
        row.get("name")
        or " ".join(str(row.get(k) or "") for k in ("firstname", "lastname")),
        150,
    )


def attachments_from_infos(infos: list, base: str) -> tuple[PlanAttachment, ...]:
    """Retain only explicit parent-visible HTTP(S) links; no file requests."""
    result = []
    for info in infos:
        for item in info.get("texts", []) if isinstance(info, dict) else []:
            if not isinstance(item, dict):
                continue
            url = item.get("href") or item.get("url")
            if not isinstance(url, str):
                continue
            url = urljoin(base, url)
            parsed = urlsplit(url)
            if (
                parsed.scheme in ("http", "https")
                and not parsed.username
                and not parsed.password
            ):
                result.append(PlanAttachment(text(item.get("text"), 150), url[:2000]))
    return tuple(result[:10])


def _student_key(value: object) -> int | None:
    """Accept numeric or explicitly student-prefixed IDs, preserving the sign."""
    if isinstance(value, bool):
        return None
    match = re.fullmatch(r"(?:StudentOnly|Student)?(-?\d+)", str(value))
    return int(match[1]) if match else None


def _id_shape(value: object) -> str:
    if isinstance(value, bool):
        return "bool"
    key = _student_key(value)
    if key is None:
        return "missing" if value is None else "other"
    prefix = (
        "int"
        if isinstance(value, int)
        else "student_string"
        if str(value).startswith("Student")
        else "numeric_string"
    )
    return prefix + ("_negative" if key < 0 else "_nonnegative")


def _assignment_note(value: str) -> bool:
    normalized = "".join(
        c for c in unicodedata.normalize("NFKD", value) if not unicodedata.combining(c)
    ).casefold()
    return (
        re.match(
            r"^(?:domaci ukol|pridelene du|domaca uloha|homework|assigned homework|hausaufgabe|praca domowa|zadanie domowe|tarea|deberes)\b",
            normalized,
        )
        is not None
    )


def _topic_note(value: str, topic: str) -> bool:
    if not topic:
        return False
    if value == topic:
        return True
    for label in (
        "Probrané učivo:",
        "Prebrané učivo:",
        "Curriculum:",
        "Topic:",
        "Lesson topic:",
    ):
        if value.startswith(label) and value[len(label) :].strip() == topic:
            return True
    return False


def _course_classes(row: dict) -> list:
    values = row.get("edupage_triedy", row.get("triedy"))
    if values is None:
        return [row.get("edupage_triedaid", row.get("triedaid"))]
    if not isinstance(values, list):
        raise PlanDataError("Invalid subject plan classes")
    return values


def parse_lessons(
    data: dict,
    child_id: int,
    first: date,
    last: date,
    base: str = "",
    directory: dict | None = None,
) -> list[LessonPlan]:
    dates = data.get("dates")
    if not isinstance(dates, dict):
        raise PlanDataError("Missing daily plan dates")
    # Do not retain the classbook's student/parent directories or absence data.
    db = data.get("dbi") or data.get("db") or directory or {}
    subjects, teachers = db.get("subjects", {}), db.get("teachers", {})
    output = {}
    stages = Counter(
        {
            name: 0
            for name in (
                "days_in_range",
                "rows",
                "lessons",
                "after_cancelled",
                "source_topics",
                "after_student",
                "after_identity",
                "with_topic",
            )
        }
    )
    member_shapes = Counter()
    for day_string, daily in dates.items():
        day = _date(day_string)
        if day is None or not first <= day <= last:
            continue
        stages["days_in_range"] += 1
        if not isinstance(daily, dict) or not isinstance(daily.get("plan"), list):
            raise PlanDataError("Invalid daily plan")
        for row in daily["plan"]:
            stages["rows"] += 1
            if not isinstance(row, dict) or row.get("type") != "lesson":
                continue
            stages["lessons"] += 1
            flags = row.get("flags") or {}
            dp = flags.get("dp0") or {}
            if dp.get("cancelled") or row.get("cancelled"):
                continue
            stages["after_cancelled"] += 1
            stages["source_topics"] += bool(dp.get("note_wd"))
            members = dp.get("studentids")
            if members is not None and not isinstance(members, list):
                raise PlanDataError("Invalid lesson student membership shape")
            if isinstance(members, list):
                member_shapes.update(_id_shape(v) for v in members)
            if (
                isinstance(members, list)
                and members
                and _student_key(child_id) not in {_student_key(v) for v in members}
            ):
                continue
            stages["after_student"] += 1
            sid = str(row.get("subjectid") or dp.get("subjectid") or "")
            period = str(row.get("period") or row.get("uniperiod") or "")
            if not sid or not period:
                continue
            stages["after_identity"] += 1
            topic = text(dp.get("note_wd"))
            stages["with_topic"] += bool(topic)
            infos = row.get("infos") or []
            notes = []
            for info in infos:
                if not isinstance(info, dict):
                    continue
                chunks = [x for x in info.get("texts", []) if isinstance(x, dict)]
                # Teacher and subject identifiers are handled separately. Do not
                # serialize arbitrary records from the shared directory.
                if any(
                    isinstance(x.get("item"), dict)
                    and ("teacherids" in x["item"] or "studentids" in x["item"])
                    for x in chunks
                ):
                    continue
                value = text(" ".join(str(x.get("text") or "") for x in chunks))
                if (
                    value
                    and not _assignment_note(value)
                    and not _topic_note(value, topic)
                    and value not in notes
                ):
                    notes.append(value)
            tids = row.get("teacherids") or dp.get("teacherids") or []
            uid = hashlib.sha256(
                f"{child_id}|{day}|{period}|{sid}".encode()
            ).hexdigest()[:24]
            output[uid] = LessonPlan(
                uid,
                day,
                period,
                sid,
                _name(subjects, sid) or sid,
                tuple(_name(teachers, t) for t in tids if _name(teachers, t)),
                topic,
                text("\n".join(notes)),
                _time(row.get("starttime") or dp.get("starttime")),
                _time(row.get("endtime") or dp.get("endtime")),
                attachments_from_infos(infos, base),
            )
            if len(output) > MAX_LESSONS:
                raise PlanDataError("Lesson plan item limit exceeded")
    _LOGGER.debug(
        "Lesson parser filters dates_received=%d stages=%s result=%d child_id_format=%s member_id_formats=%s",
        len(dates),
        dict(stages),
        len(output),
        _id_shape(child_id),
        dict(member_shapes),
    )
    return sorted(
        output.values(),
        key=lambda x: (x.date, x.start_time or time.min, x.period, x.subject_id),
    )


def parse_subject_plan(
    data: dict,
    metadata: dict,
    today: date | None = None,
) -> SubjectPlan:
    today = today or date.today()
    rows = data.get("titlesPlan")
    if not isinstance(rows, list):
        raise PlanDataError("Missing subject plan topics")
    if len(rows) > MAX_TOPICS:
        raise PlanDataError("Subject topic limit exceeded")
    chapters = {
        str(c.get("gradeid")): c
        for c in data.get("chaptersPlan", [])
        if isinstance(c, dict)
    }
    dates = [_date(r.get("lastTaught")) for r in rows if isinstance(r, dict)]
    recent = max((d for d in dates if d and d <= today), default=None)
    topics = []
    for row in rows:
        if not isinstance(row, dict) or not row.get("name"):
            continue
        taught = _date(row.get("lastTaught"))
        chapter = chapters.get(str(row.get("gradeid")), {})
        # The observed source has no explicit current-topic flag. Expose the
        # latest actually taught topic with its basis, never forecast progress.
        current = recent is not None and taught == recent
        topics.append(
            SubjectPlanTopic(
                str(row.get("titleid", "")),
                text(row["name"]),
                text(chapter.get("name"), 200),
                text(chapter.get("term"), 100) or None,
                taught,
                tuple(
                    d
                    for x in row.get("oduceneHodiny", [])
                    if isinstance(x, dict) and (d := _date(x.get("datum"))) is not None
                ),
                row.get("done") is True,
                current,
                "latest_taught" if current else None,
            )
        )
    return SubjectPlan(
        str(metadata["planid"]),
        str(metadata.get("edupage_predmetid", metadata.get("predmetid", ""))),
        text(metadata.get("predmetMeno"), 150),
        text(metadata.get("menaUcitelov"), 200),
        tuple(topics),
    )
