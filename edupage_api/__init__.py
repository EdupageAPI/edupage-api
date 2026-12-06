import functools
from datetime import date, datetime
from io import TextIOWrapper
from typing import Optional, Union

import requests
from requests import Response

from edupage_api.classes import Class, Classes
from edupage_api.classrooms import Classroom, Classrooms
from edupage_api.cloud import Cloud, EduCloudFile
from edupage_api.custom_request import CustomRequest
from edupage_api.grades import EduGrade, EduTextGrade, Grades, Term
from edupage_api.homework import EduHomework, Homework, HomeworkCategory, HomeworkType
from edupage_api.login import Login
from edupage_api.login_session import LoginSession
from edupage_api.twofactor import TwoFactorLogin
from edupage_api.lunches import Lunches, Meals
from edupage_api.messages import Messages
from edupage_api.module import EdupageModule
from edupage_api.parent import Parent, SchoolAccount, SchoolChild
from edupage_api.people import (
    EduAccount,
    EduStudent,
    EduStudentSkeleton,
    EduTeacher,
    People,
    UnknownTeacher,
)
from edupage_api.ringing import RingingTime, RingingTimes
from edupage_api.subjects import Subject, Subjects
from edupage_api.substitution import Substitution, TimetableChange
from edupage_api.timeline import TimelineEvent, TimelineEvents
from edupage_api.timetables import Timetable, Timetables
from edupage_api.attendance import (
    Attendance,
    AttendanceStatistic,
    AttendanceStatDetail,
    Arrival,
    LessonAttendance,
)


class Edupage(EdupageModule):
    def __init__(self, request_timeout=5):
        """Initialize `Edupage` object.

        Args:
            request_timeout (int, optional): Length of request timeout in seconds.
                If want to upload bigger files, you will have to increase its value.
                Defaults to `5`.
        """

        self.data = None
        self.is_logged_in = False
        self.subdomain = None
        self.gsec_hash = None
        self.school_settings = None
        self.username = None
        self._selected_child_id = None

        self.session = requests.session()
        self.session.request = functools.partial(
            self.session.request, timeout=request_timeout
        )

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        self.logout()

    def login(
        self, username: str, password: str, subdomain: str
    ) -> TwoFactorLogin | None:
        """Login while specifying the subdomain to log into.

        Args:
            username (str): Your username.
            password (str): Your password.
            subdomain (str): Subdomain of your school (https://{subdomain}.edupage.org).

        Returns:
            TwoFactorLogin | None: Returns `None` if no second factor was needed to login,
            or the `TwoFactorLogin` object that is used to complete 2fa.
        """

        return Login(self).login(username, password, subdomain)

    def login_auto(self, username: str, password: str) -> TwoFactorLogin | None:
        """Login using https://portal.edupage.org. If this doesn't work, please use `Edupage.login`.

        Args:
            username (str): Your username.
            password (str): Your password.

        Returns:
            TwoFactorLogin | None: Returns `None` if no second factor was needed to login,
            or the `TwoFactorLogin` object that is used to complete 2fa.
        """

        return Login(self).login(username, password)

    def logout(self):
        """Log out of EduPage, invalidating the session on the server.

        The `Edupage` object is reset to its logged-out state and can be used
        to log in again. Calling this while not logged in only clears local state.
        """

        LoginSession(self).logout()

    def get_students(self) -> list[EduStudent] | None:
        """Get list of all students in your class.

        Returns:
            list[EduStudent] | None: List of `EduStudent`s.
        """

        return People(self).get_students()

    def get_all_students(self) -> list[EduStudentSkeleton] | None:
        """Get list of all students in your school.

        Returns:
            list[EduStudentSkeleton] | None: List of `EduStudentSkeleton`s.
        """

        return People(self).get_all_students()

    def get_teachers(self) -> list[EduTeacher] | None:
        """Get list of all teachers in your school.

        Returns:
            list[EduTeacher] | None: List of `EduTeacher`s.
        """

        return People(self).get_teachers()

    def get_classrooms(self) -> list[Classroom] | None:
        """Get list of all classrooms in your school.

        Returns:
            list[Classroom] | None: List of `Classroom`s.
        """

        return Classrooms(self).get_classrooms()

    def get_classes(self) -> list[Class] | None:
        """Get list of all classes in your school.

        Returns:
            list[Class] | None: List of `Class`es.
        """

        return Classes(self).get_classes()

    def get_subjects(self) -> list[Subject] | None:
        """Get list of all subjects in your school.

        Returns:
            list[Subject] | None: List of `Subject`s.
        """

        return Subjects(self).get_subjects()

    def get_attendance_statistics(
        self, date: date, user_id: str | None = None
    ) -> AttendanceStatistic:
        """Get a count of excused/unexcused/absent/late (and more) lessons.

        Args:
            date (datetime.date): Date from which you want attendance statistics.
            user_id (str | None, optional): Whose attendance to get, e.g. `"Student123"`.
                Defaults to the logged-in student, or on a parent account to the child
                selected with `Edupage.switch_to_child`.

        Returns:
            AttendanceStatistic: The fetched statistics

        Raises:
            MissingDataException: The requested date has no available statistics.
            MissingDataException: A parent account didn't select a child and passed no `user_id`.
            InsufficientPermissionsException: This account can't see the attendance of `user_id`.
        """

        return Attendance(self).get_attendance_statistics(date, user_id)

    def get_days_with_available_attendance(
        self, user_id: str | None = None
    ) -> list[date]:
        """Get all dates where attendance data is available.

        Args:
            user_id (str | None, optional): Whose attendance to get, e.g. `"Student123"`.
                Defaults to the logged-in student, or on a parent account to the child
                selected with `Edupage.switch_to_child`.

        Returns:
            list[datetime.date]: A list of all dates where attendance data is available.

        Raises:
            MissingDataException: A parent account didn't select a child and passed no `user_id`.
            InsufficientPermissionsException: This account can't see the attendance of `user_id`.
        """

        return Attendance(self).get_days_with_available_attendance(user_id)

    def get_lesson_attendance(
        self, user_id: str | None = None
    ) -> list[LessonAttendance]:
        """Get every lesson with an attendance record (absence, late arrival, leaving early, ...).

        Args:
            user_id (str | None, optional): Whose attendance to get, e.g. `"Student123"`.
                Defaults to the logged-in student, or on a parent account to the child
                selected with `Edupage.switch_to_child`.

        Returns:
            list[LessonAttendance]: One entry per recorded lesson, with the absence type and excuse note.
                Records keyed by a start time or a part of the day have no `period`, whole-day records have no times.

        Raises:
            MissingDataException: The attendance page didn't contain attendance data.
            MissingDataException: A parent account didn't select a child and passed no `user_id`.
            InsufficientPermissionsException: This account can't see the attendance of `user_id`.
        """

        return Attendance(self).get_lesson_attendance(user_id)

    def get_arrivals(self, user_id: str | None = None) -> dict[str, Arrival]:
        """Get arrival and departure times from the attendance page.

        Note:
            The attendance page only lists them on some days, e.g. days with an absence,
            so most days have no entry. Recent arrivals are also in the timeline,
            as `EventType.ARRIVAL_TO_SCHOOL` events.

        Args:
            user_id (str | None, optional): Whose attendance to get, e.g. `"Student123"`.
                Defaults to the logged-in student, or on a parent account to the child
                selected with `Edupage.switch_to_child`.

        Returns:
            dict[str, Arrival]: The keys of the dict are dates of the arrival in "YYYY-mm-dd" format (%Y-%m-%d).
                You don't have to rely on the keys of the dictionary, there is also a `Arrival.date` property.

        Raises:
            MissingDataException: A parent account didn't select a child and passed no `user_id`.
            InsufficientPermissionsException: This account can't see the attendance of `user_id`.
        """

        return Attendance(self).get_arrivals(user_id)

    def send_message(self, recipients: list[EduAccount] | EduAccount, body: str) -> int:
        """Send message.

        Args:
            recipients (list[EduAccount] | EduAccount): The recipient of your message, or a list of recipients.
            body (str): Body of your message.

        Returns:
            int: The timeline id of the new message.
        """

        return Messages(self).send_message(recipients, body)

    def get_my_timetable(self, date: date) -> Timetable | None:
        """Get timetable for the logged-in user on a specified date.

        Args:
            date (datetime.date): The date for which you want to get timetable

        Returns:
            Timetable | None: `Timetable` object for the specified date, if available; otherwise, `None`.
        """

        return Timetables(self).get_my_timetable(date)

    def get_meals(self, date: date) -> Meals | None:
        """Get lunches.

        Args:
            date (datetime.date): Date from which you want to get lunches.

        Returns:
            Meals | None: The meals for `date`.
        """

        return Lunches(self).get_meals(date)

    def get_notifications(self) -> list[TimelineEvent]:
        """Get list of all available notifications.

        Returns:
            list[TimelineEvent]: List of `TimelineEvent`s.
        """

        return TimelineEvents(self).get_notifications()

    def get_notification_history(self, date_from: date) -> list[TimelineEvent]:
        """Get a list of all available notifications since `date_from` (until now).

        This method can be used instead of `get_notifications` if notifications older than
        1 month are needed.

        Args:
            date_from (datetime.date): The first day of the date range

        Returns:
            list[TimelineEvent]: List of all notifications since `date_from` up to now.
        """
        return TimelineEvents(self).get_notifications_history(date_from)

    def get_message_replies(self, message_id: int) -> list[TimelineEvent]:
        """Get every reply in a message's thread.

        `get_notifications` and `get_notification_history` only include some of the
        replies, so `TimelineEvent.reaction_count` can be higher than the replies
        you see there. This loads the whole thread, like opening it on the website.

        Args:
            message_id (int): `event_id` of the original message
                (an `EventType.MESSAGE` event whose `response_to` is `None`).

        Returns:
            list[TimelineEvent]: The replies, without the original message.

        Raises:
            RequestError: If EduPage returns an error status.
            MissingDataException: If the response has no thread.
        """
        return TimelineEvents(self).get_message_replies(message_id)

    def cloud_upload(self, fd: TextIOWrapper) -> EduCloudFile:
        """Upload file to EduPage cloud.

        Args:
            fd (TextIOWrapper): File you want to upload.

        Returns:
            EduCloudFile: Object of uploaded file.
        """

        return Cloud(self).upload_file(fd)

    def get_grades(self) -> list[EduGrade]:
        """Get a list of all available grades.

        Returns:
            list[EduGrade]: List of `EduGrade`s.
        """

        return Grades(self).get_grades(year=None, term=None)

    def get_text_grades(self) -> list[EduTextGrade]:
        """Get a list of all text grades (commendations).

        Returns:
            list[EduTextGrade]: List of `EduTextGrade`s
        """

        return Grades(self).get_text_grades(year=None, term=None)

    def get_grades_for_term(self, year: int, term: Term) -> list[EduGrade]:
        """Get a list of all available grades for a given year and term

        Returns:
            list[EduGrade]: List of `EduGrade`s
        """

        return Grades(self).get_grades(year=year, term=term)

    def get_text_grades_for_term(self, year: int, term: Term) -> list[EduTextGrade]:
        """Get a list of all available text grades (commendations) for a given year and term

        Returns:
            list[EduTextGrade]: List of `EduTextGrade`s
        """

        return Grades(self).get_text_grades(year=year, term=term)

    def get_homework(
        self, date_from: date | None = None, date_to: date | None = None
    ) -> list[EduHomework]:
        """Get homework and announced exams (the "DÚ / písemky" page).

        On a parent account, the list is for the selected child only (see `get_selected_child()`).
        Use `switch_to_child()` to get another child's homework.

        Args:
            date_from (datetime.date, optional): Start of the range. Defaults to the first day of the current school year.
            date_to (datetime.date, optional): End of the range. Defaults to the last day of the current school year.

        Returns:
            list[EduHomework]: List of `EduHomework`s, without deleted ones.

        Raises:
            MissingDataException: The page didn't contain the homework list,
                or the school settings from login are missing.
        """

        return Homework(self).get_homework(date_from, date_to)

    def get_user_id(self) -> str:
        """Get your EduPage user ID.

        Returns:
            str: Your EduPage user ID.
        """

        return self.data.get("userid")

    def custom_request(
        self, url: str, method: str, data: str = "", headers: dict = {}
    ) -> Response:
        """Send custom request to EduPage.

        Args:
            url (str): URL endpoint.
            method (str): Method (`GET` or `POST`).
            data (str, optional): Request data. Defaults to `""`.
            headers (dict, optional): Request headers. Defaults to `{}`.

        Returns:
            Response: Response.
        """

        return CustomRequest(self).custom_request(url, method, data, headers)

    def get_missing_teachers(
        self, date: date
    ) -> list[EduTeacher | UnknownTeacher] | None:
        """Get missing teachers for a given date.

        Args:
            date (datetime.date): The date you want to get this information for.

        Returns:
            list[EduTeacher | UnknownTeacher] | None: List of the missing teachers for `date`.
                Teachers who are listed as missing, but are not in the school's list of teachers, are returned as `UnknownTeacher`s.
        """
        return Substitution(self).get_missing_teachers(date)

    def get_timetable_changes(self, date: date) -> list[TimetableChange]:
        """Get the changes in the timetable for a given date.

        Args:
            date (datetime.date): The date you want to get this information for.

        Returns:
            list[TimetableChange]: List of changes in the timetable.
        """
        return Substitution(self).get_timetable_changes(date)

    def get_school_year(self) -> int:
        """Returns the current school year.

        Returns:
            int: The starting year of the current school year.
        """
        return Timetables(self).get_school_year()

    def get_timetable(
        self,
        target: EduTeacher | EduStudent | Class | Classroom,
        date: date,
    ) -> Timetable | None:
        """Get timetable of a teacher, student, class, or classroom for a specific date.

        Args:
            target (EduTeacher | EduStudent | Class | Classroom): The target entity whose timetable you want.
            date (datetime.date): The date for which you want the timetable.

        Returns:
            Timetable | None: `Timetable` object for the specified date, if available; otherwise, `None`.
        """

        return Timetables(self).get_timetable(target, date)

    def get_next_ringing_time(self, date_time: datetime) -> RingingTime:
        """Get the next lesson's ringing time for given `date_time`.

        Args:
            date_time (datetime.datetime): The (date)time you want to get this information for.

        Returns:
            RingingTime: The type (break or lesson) and time of the next ringing.
        """
        return RingingTimes(self).get_next_ringing_time(date_time)

    def get_school_accounts(self) -> list[SchoolAccount]:
        """Get every school account of your parent account together with its children - can only be used on parent accounts.

        Returns:
            list[SchoolAccount]: The subdomain of each school, whether it is the one you're currently logged into, and the children of that school.
        """
        return Parent(self).get_school_accounts()

    def get_children(self) -> list[SchoolChild]:
        """Get the children of this parent account in all schools - can only be used on parent accounts.

        Returns:
            list[SchoolChild]: The children, usable with `switch_to_child()`.
        """
        return Parent(self).get_children()

    def get_selected_child(self) -> SchoolChild | None:
        """Get the child whose data you currently get - can only be used on parent accounts.

        Edupage always has one child selected. After logging in or switching to another school,
        it is usually the school's first child.

        Returns:
            SchoolChild | None: The selected child, or `None` if Edupage didn't say which one it is.
        """
        return Parent(self).get_selected_child()

    def switch_to_child(self, child: SchoolChild | EduAccount | int):
        """Switch to an account of a child - can only be used on parent accounts.

        If `child` is a `SchoolChild` from another school, this switches to that school first.
        An `EduAccount` or an `int` must be a child of the current school.

        Args:
            child (SchoolChild | EduAccount | int): The child (or its `person_id`) you want to switch to.

        Raises:
            InvalidChildException: Edupage refused to switch to the child.
            InvalidSchoolException: Edupage refused to switch to the child's school.

        Note:
            When you switch to a child account, all other methods will return data as if you were logged in as `child`.
            Switching schools gives the session a new session id.
        """
        Parent(self).switch_to_child(child)

    def switch_to_school(self, school: SchoolAccount | str):
        """Switch to the account of another school - can only be used on parent accounts.

        Afterwards, this object works with that school (its children, timetable, grades etc.),
        and Edupage selects one of its children, usually the first one (see `get_selected_child()`).
        The session gets a new session id, so a session id saved earlier (e.g. for `Edupage.from_session_id`) won't be the current one.

        Args:
            school (SchoolAccount | str): A school from `get_school_accounts()` or its subdomain.

        Raises:
            InvalidSchoolException: If your parent account has no access to that school.
        """
        Parent(self).switch_to_school(school)

    @classmethod
    def from_session_id(cls, session_id: str, subdomain: str, username: str):
        """Create an `Edupage` instance with a session id and subdomain.

        Args:
            session_id (str): The `PHPSESSID` cookie.
            subdomain (str): Subdomain of the school which cookie is from.
            username (str): The username of the account this session_id is from.

        Returns:
            Edupage: A new `Edupage` instance.
        """
        instance = cls()

        LoginSession(instance).reload_data(subdomain, session_id, username)

        return instance
