"""Synthetic fixtures only; no private school payloads."""

import json
import unittest
from datetime import date
from types import SimpleNamespace
from unittest.mock import Mock

from edupage_api._lesson_plan_parser import (
    parse_lessons,
    parse_subject_plan,
    widget_data,
)
from edupage_api.exceptions import PlanDataError
from edupage_api.lesson_plans import LessonPlans

DAY = date(2026, 11, 20)


def lesson(topic="Fractions", period="1", child="1"):
    return {
        "type": "lesson",
        "subjectid": "2",
        "period": period,
        "teacherids": ["3"],
        "starttime": "08:30",
        "endtime": "09:15",
        "infos": [{"texts": [{"text": "Bring a ruler"}]}],
        "flags": {"dp0": {"note_wd": topic, "studentids": [child]}},
    }


def payload(rows):
    return {
        "dates": {str(DAY): {"plan": rows}},
        "db": {
            "subjects": {"2": {"name": "Math"}},
            "teachers": {"3": {"firstname": "Example", "lastname": "Teacher"}},
            "students": {"999": {"name": "PRIVATE_OTHER"}},
        },
    }


class ParserTests(unittest.TestCase):
    def test_empty_holiday_and_missing_topic(self):
        for rows in ([], [{"type": "event", "name": "Holiday"}]):
            self.assertEqual(parse_lessons(payload(rows), 1, DAY, DAY), [])
        row = parse_lessons(payload([lesson("")]), 1, DAY, DAY)[0]
        self.assertEqual(row.topic, "")
        self.assertEqual(row.note, "Bring a ruler")

    def test_content_change_has_same_uid_and_no_duplicate(self):
        a = parse_lessons(payload([lesson(), lesson()]), 1, DAY, DAY)
        b = parse_lessons(payload([lesson("New topic")]), 1, DAY, DAY)
        self.assertEqual(len(a), 1)
        self.assertEqual(a[0].uid, b[0].uid)
        self.assertEqual(a[0].subject, "Math")
        self.assertEqual(a[0].teachers, ("Example Teacher",))
        self.assertNotIn("PRIVATE", repr(a))

    def test_attachments_and_long_text(self):
        row = lesson("<b>Fractions</b>" + "x" * 2500)
        row["infos"] = [
            {
                "texts": [
                    {"text": "Worksheet", "url": "/files/a.pdf"},
                    {"url": "javascript:alert(1)"},
                    {"url": "https://user:secret@example.test/"},
                ]
            }
        ]
        r = parse_lessons(payload([row]), 1, DAY, DAY, "https://school.edupage.org/")[0]
        self.assertEqual(len(r.topic), 2000)
        self.assertEqual(len(r.attachments), 1)
        self.assertEqual(r.attachments[0].url, "https://school.edupage.org/files/a.pdf")

    def test_other_children_cancelled_and_outside_range(self):
        row = lesson()
        row["flags"]["dp0"]["cancelled"] = True
        self.assertEqual(
            parse_lessons(payload([lesson(child="999"), row]), 1, DAY, DAY), []
        )
        self.assertEqual(
            parse_lessons(
                payload([lesson()]), 1, date(2026, 11, 21), date(2026, 11, 22)
            ),
            [],
        )

    def test_invalid_or_excessive_data_is_not_empty_success(self):
        for data in ({}, {"dates": {str(DAY): {"plan": None}}}):
            with self.assertRaises(PlanDataError):
                parse_lessons(data, 1, DAY, DAY)
        with self.assertRaises(PlanDataError):
            parse_lessons(
                payload([lesson(period=str(p)) for p in range(401)]), 1, DAY, DAY
            )

    def test_literal_json_only(self):
        self.assertEqual(
            widget_data(
                'x.ecourseStandards({"subjects":[]});evil();', "ecourseStandards"
            ),
            {"subjects": []},
        )
        with self.assertRaises(PlanDataError):
            widget_data("x.ecourseStandards(evil())", "ecourseStandards")

    def test_latest_actual_topic_not_forecast(self):
        d = {
            "titlesPlan": [
                {
                    "titleid": 1,
                    "name": "Old",
                    "lastTaught": "2026-11-18",
                    "done": True,
                    "gradeid": 1,
                },
                {
                    "titleid": 2,
                    "name": "Current",
                    "lastTaught": "2026-11-20",
                    "done": True,
                    "gradeid": 1,
                    "oduceneHodiny": [{"datum": "2026-11-20", "hodina": "1"}],
                },
                {"titleid": 3, "name": "Future", "lastTaught": None, "done": False},
            ],
            "chaptersPlan": [{"gradeid": 1, "name": "Numbers", "term": "November"}],
        }
        r = parse_subject_plan(d, {"planid": 12, "predmetMeno": "Math"}, DAY)
        self.assertEqual([t.title for t in r.topics if t.current], ["Current"])
        self.assertEqual(r.topics[1].current_basis, "latest_taught")
        self.assertEqual(r.topics[1].period, "November")
        self.assertEqual(
            parse_subject_plan({"titlesPlan": []}, {"planid": 12}, DAY).topics, ()
        )


class TransportTests(unittest.TestCase):
    def setUp(self):
        self.api = Mock(subdomain="school", data={"dbi": {}}, is_logged_in=True)
        self.module = LessonPlans(self.api)

    def response(self, body):
        return SimpleNamespace(
            text=body,
            url="https://school.edupage.org/user/",
            raise_for_status=lambda: None,
        )

    def test_range_uses_classbook_token_and_selected_child(self):
        self.api.session.get.return_value = self.response(
            'x._gclass="DashboardDiv";x._gparam="gpid=10&gsh=wrong";y._gclass="DashboardClassbook";y._gparam="gpid=11&gsh=token";'
        )
        self.api.session.post.return_value = self.response(
            'fill("Student1", ' + json.dumps(payload([lesson()])) + ", []);"
        )
        self.assertEqual(len(self.module.get_lesson_plans(1, DAY, DAY)), 1)
        self.api.switch_to_child.assert_called_once_with(1)
        d = self.api.session.post.call_args.kwargs["data"]
        self.assertEqual(d["user"], "Student1")
        self.assertEqual(d["gpid"], "11")
        self.assertEqual(d["changes"], "{}")
        self.assertEqual(d["action"], "loadData")
        self.api.switch_to_parent.assert_not_called()

    def test_wrong_child_response_rejected(self):
        self.api.session.get.return_value = self.response(
            'x._gclass="DashboardClassbook";x._gparam="gpid=11&gsh=token";'
        )
        self.api.session.post.return_value = self.response(
            'fill("Student999", {"dates":{}}, []);'
        )
        with self.assertRaises(PlanDataError):
            self.module.get_lesson_plans(1, DAY, DAY)

    def test_failed_selection_never_requests_previous_child_data(self):
        self.api.switch_to_child.side_effect = RuntimeError("selection failed")
        with self.assertRaises(RuntimeError):
            self.module.get_subject_plans(999)
        self.api.session.get.assert_not_called()

    def test_only_assigned_plans_not_global_catalogue(self):
        listing = {
            "subjects": [
                {"subjectid": "global:math"},
                {"isPlan": True, "valid": True, "planid": 12, "predmetMeno": "Math"},
            ]
        }
        self.api.session.get.side_effect = [
            self.response("x.ecourseStandards(" + json.dumps(listing) + ");"),
            self.response('x.etestPlanBrowser({"planid":"12","titlesPlan":[]});'),
        ]
        self.assertEqual(len(self.module.get_subject_plans(1)), 1)
        self.assertEqual(self.api.session.get.call_count, 2)
        self.api.session.post.assert_not_called()
        self.api.switch_to_parent.assert_not_called()

    def test_empty_school_and_invalid_range(self):
        self.api.session.get.return_value = self.response(
            'x.ecourseStandards({"subjects":[]});'
        )
        self.assertEqual(self.module.get_subject_plans(1), [])
        with self.assertRaises(ValueError):
            self.module.get_lesson_plans(1, DAY, date(2027, 1, 1))


class ObservedSchemaTests(unittest.TestCase):
    def test_classbook_uses_dbi_not_db_for_names(self):
        d = payload([lesson()])
        d["dbi"] = d.pop("db")
        r = parse_lessons(d, 1, DAY, DAY)[0]
        self.assertEqual(r.subject, "Math")
        self.assertEqual(r.teachers, ("Example Teacher",))

    def test_other_class_and_old_year_plan_never_requested(self):
        api = Mock(
            subdomain="school",
            is_logged_in=True,
            data={"dbi": {"students": {"1": {"classid": 4}}}, "dp": {"year": 2026}},
        )
        plans = [
            {"isPlan": True, "planid": 12, "edupage_triedy": [4], "rok": 2026},
            {"isPlan": True, "planid": 13, "edupage_triedy": [9], "rok": 2026},
            {"isPlan": True, "planid": 14, "edupage_triedy": [4], "rok": 2025},
        ]

        def response(body):
            return SimpleNamespace(
                text=body,
                url="https://school.edupage.org/elearning/",
                raise_for_status=lambda: None,
            )

        api.session.get.side_effect = [
            response("x.ecourseStandards(" + json.dumps({"subjects": plans}) + ");"),
            response('x.etestPlanBrowser({"planid":"12","titlesPlan":[]});'),
        ]
        self.assertEqual(len(LessonPlans(api).get_subject_plans(1)), 1)
        self.assertEqual(api.session.get.call_count, 2)
        self.assertEqual(api.session.get.call_args.kwargs["params"]["planid"], "12")

    def test_alternating_children_always_select_target_before_read(self):
        api = Mock(subdomain="school", data={"dbi": {}}, is_logged_in=True)

        def response(body):
            return SimpleNamespace(
                text=body,
                url="https://school.edupage.org/user/",
                raise_for_status=lambda: None,
            )

        api.session.get.return_value = response(
            'x._gclass="DashboardClassbook";x._gparam="gpid=11&gsh=token";'
        )
        selected = []
        api.switch_to_child.side_effect = lambda child: selected.append(child)

        def post(url, **kwargs):
            child = selected[-1]
            self.assertEqual(kwargs["data"]["user"], f"Student{child}")
            return response(
                f'fill("Student{child}", '
                + json.dumps(
                    payload([lesson(topic=f"Child {child}", child=str(child))])
                )
                + ", []);"
            )

        api.session.post.side_effect = post
        module = LessonPlans(api)
        for child in (1, 2, 1):
            self.assertEqual(
                module.get_lesson_plans(child, DAY, DAY)[0].topic, f"Child {child}"
            )
        self.assertEqual(selected, [1, 2, 1])
        api.switch_to_parent.assert_not_called()


class SignedIdRegressionTests(unittest.TestCase):
    def test_raw_class_id_overrides_sign_stripped_student_object(self):
        api = Mock(
            subdomain="school",
            is_logged_in=True,
            data={"dbi": {"students": {"-1": {"classid": "-4"}}}, "dp": {"year": 2026}},
        )
        plans = [
            {"isPlan": True, "planid": 12, "edupage_triedy": [-4], "rok": 2026},
            {"isPlan": True, "planid": 13, "edupage_triedy": [4], "rok": 2026},
        ]

        def response(body):
            return SimpleNamespace(
                text=body,
                url="https://school.edupage.org/elearning/",
                raise_for_status=lambda: None,
            )

        api.session.get.side_effect = [
            response("x.ecourseStandards(" + json.dumps({"subjects": plans}) + ");"),
            response('x.etestPlanBrowser({"planid":"12","titlesPlan":[]});'),
        ]
        child = SimpleNamespace(person_id=-1, class_id=4)
        self.assertEqual(len(LessonPlans(api).get_subject_plans(child)), 1)
        self.assertEqual(api.session.get.call_args.kwargs["params"]["planid"], "12")

    def test_signed_and_student_prefixed_members_but_never_opposite_sign(self):
        for member in (-1, "-1", "Student-1", "StudentOnly-1"):
            self.assertEqual(
                len(parse_lessons(payload([lesson(child=member)]), -1, DAY, DAY)), 1
            )
        self.assertEqual(parse_lessons(payload([lesson(child="1")]), -1, DAY, DAY), [])

    def test_partial_holiday_range_is_completed_with_bounded_reads(self):
        api = Mock(subdomain="school", is_logged_in=True, data={"dbi": {}})

        def response(body):
            return SimpleNamespace(
                text=body,
                url="https://school.edupage.org/user/",
                raise_for_status=lambda: None,
            )

        api.session.get.return_value = response(
            'x._gclass="DashboardClassbook";x._gparam="gpid=11&gsh=token";'
        )
        first = date(2026, 11, 16)
        last = date(2026, 11, 20)
        requested = []

        def post(url, **kwargs):
            day = kwargs["data"]["date"]
            requested.append(day)
            # Model a server ignoring dateto and returning just the selected day.
            d = {
                "dates": {
                    day: {"plan": [] if day < "2026-11-18" else [lesson(child="-1")]}
                }
            }
            return response('fill("Student-1", ' + json.dumps(d) + ", []);")

        api.session.post.side_effect = post
        rows = LessonPlans(api).get_lesson_plans(-1, first, last)
        self.assertEqual(len(rows), 3)
        self.assertEqual(len(requested), 5)
        self.assertEqual(
            {r.date.isoformat() for r in rows},
            {"2026-11-18", "2026-11-19", "2026-11-20"},
        )
        api.switch_to_parent.assert_not_called()

    def test_uncovered_day_is_failure_not_empty_success(self):
        api = Mock(subdomain="school", is_logged_in=True, data={"dbi": {}})

        def response(body):
            return SimpleNamespace(
                text=body,
                url="https://school.edupage.org/user/",
                raise_for_status=lambda: None,
            )

        api.session.get.return_value = response(
            'x._gclass="DashboardClassbook";x._gparam="gpid=11&gsh=token";'
        )
        api.session.post.return_value = response('fill("Student-1", {"dates":{}}, []);')
        with self.assertRaises(PlanDataError):
            LessonPlans(api).get_lesson_plans(-1, DAY, DAY)
        self.assertEqual(api.session.post.call_count, 2)

    def test_diagnostics_are_counts_and_shapes_without_content(self):
        with self.assertLogs("edupage_api", level="DEBUG") as logs:
            parse_lessons(
                payload([lesson(topic="PRIVATE_TOPIC", child="Student-1")]),
                -1,
                DAY,
                DAY,
            )
        value = " ".join(logs.output)
        self.assertIn("after_student", value)
        self.assertIn("student_string_negative", value)
        self.assertNotIn("PRIVATE", value)


class ReloadBrowserViewTests(unittest.TestCase):
    def test_selected_course_bootstrap_is_also_an_assigned_plan_directory(self):
        api = Mock(
            subdomain="school",
            is_logged_in=True,
            data={"dbi": {"students": {"-1": {"classid": -4}}}, "dp": {"year": 2026}},
        )
        courses = {
            "12": {
                "planid": 12,
                "predmetid": 2,
                "predmetMeno": "Math",
                "triedy": [-4],
                "rok": 2026,
            },
            "13": {
                "planid": 13,
                "predmetid": 3,
                "predmetMeno": "English",
                "triedy": [-4],
                "rok": 2026,
            },
            "99": {"planid": 99, "predmetid": 4, "triedy": [-9], "rok": 2026},
        }

        def response(body):
            return SimpleNamespace(
                text=body,
                url="https://school.edupage.org/elearning/",
                raise_for_status=lambda: None,
            )

        listing = {
            "subjects": [
                {
                    "isPlan": True,
                    "planid": 12,
                    "edupage_predmetid": 2,
                    "edupage_triedy": [-4],
                    "rok": 2026,
                },
                {
                    "isPlan": True,
                    "planid": 13,
                    "edupage_predmetid": 3,
                    "edupage_triedy": [-4],
                    "rok": 2026,
                },
            ]
        }
        state = {"selected": None}

        def get(url, **kwargs):
            plan = kwargs["params"].get("planid")
            if plan is None and state["selected"] is None:
                return response("x.ecourseStandards(" + json.dumps(listing) + ");")
            if plan is not None:
                state["selected"] = str(plan)
            d = {"planid": state["selected"], "titlesPlan": [], "courses": courses}
            return response("x.etestPlanBrowser(" + json.dumps(d) + ");")

        api.session.get.side_effect = get
        module = LessonPlans(api)
        first = module.get_subject_plans(-1)
        again = module.get_subject_plans(-1)
        self.assertEqual([p.plan_id for p in first], ["12", "13"])
        self.assertEqual([p.plan_id for p in again], ["12", "13"])
        self.assertEqual([p.subject_id for p in again], ["2", "3"])
        api.switch_to_parent.assert_not_called()

    def test_incomplete_selected_directory_is_explicit_and_safe(self):
        api = Mock(subdomain="school", is_logged_in=True, data={})
        api.session.get.return_value = SimpleNamespace(
            text='x.etestPlanBrowser({"planid":12,"titlesPlan":[]});',
            url="https://school.edupage.org/elearning/",
            raise_for_status=lambda: None,
        )
        with self.assertRaises(PlanDataError) as error:
            LessonPlans(api).get_subject_plans(-1)
        self.assertEqual(str(error.exception), "Missing assigned subject courses")

    def test_homework_history_is_omitted_notes_are_deduplicated(self):
        r = lesson()
        r["infos"] = [
            {"texts": [{"text": "Bring paper for Fractions"}]},
            {"texts": [{"text": "Probrané učivo: Fractions"}]},
            {
                "texts": [
                    {
                        "text": "Domácí úkol (<– Středa): Domácí úkol (<– Středa): PRIVATE_HISTORY"
                    }
                ]
            },
            {"texts": [{"text": "Přidělené DÚ: Private homework"}]},
            {"texts": [{"text": "Bring a ruler"}]},
            {"texts": [{"text": "Bring a ruler"}]},
            {"texts": [{"text": "Co přinést: barevné papíry"}]},
        ]
        parsed = parse_lessons(payload([r]), 1, DAY, DAY)[0]
        self.assertEqual(
            parsed.note,
            "Bring paper for Fractions Bring a ruler Co přinést: barevné papíry",
        )
        self.assertNotIn("PRIVATE", parsed.note)
        self.assertEqual(parsed.topic, "Fractions")
