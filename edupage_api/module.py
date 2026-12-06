import json
import urllib.parse
from datetime import datetime
from enum import Enum
from functools import wraps
from typing import Optional

import requests

from edupage_api.exceptions import (
    ExpiredSessionException,
    MissingDataException,
    NotAnOnlineLessonError,
    NotLoggedInException,
    NotParentException,
    RequestError,
)


class EdupageModule:
    subdomain: str
    session: requests.Session
    data: dict
    is_logged_in: bool
    gsec_hash: str
    school_settings: dict | None
    username: str


class Module:
    def __init__(self, edupage: EdupageModule):
        self.edupage = edupage


class ModuleHelper:
    # Helper Functions

    @staticmethod
    def parse_int(val: str | int) -> int | None:
        if isinstance(val, int):
            return val

        try:
            return int("".join(filter(str.isdigit, val)))
        except ValueError:
            return None

    """
    If any argument of this function is none, it throws MissingDataException
    """

    @staticmethod
    def assert_none(*args):
        if None in args:
            raise MissingDataException()

    @staticmethod
    def parse_enum(string: str, enum_type: Enum):
        filtered = list(filter(lambda x: x.value == string, list(enum_type)))

        if not filtered:
            return None

        return filtered[0]

    @staticmethod
    def return_first_not_null(*args):
        for x in args:
            if x:
                return x

    @staticmethod
    def urlencode(string: str) -> str:
        return urllib.parse.quote(string)

    @staticmethod
    def encode_form_data(data: dict) -> str:
        output = ""
        for i, key in enumerate(data.keys(), start=0):
            value = data[key]
            entry = f"{ModuleHelper.urlencode(key)}={ModuleHelper.urlencode(value)}"

            output += f"&{entry}" if i != 0 else entry
        return output

    @staticmethod
    def parse_inline_json(html: str, marker: str) -> dict:
        """Parse the JSON object passed to `marker` in an inline script,
        e.g. `$j("#x").homeworklist({...});`."""
        if marker not in html:
            raise MissingDataException(f"{marker!r} not found in page")
        start = html.index("{", html.index(marker))
        return json.JSONDecoder().raw_decode(html, start)[0]

    @staticmethod
    def strptime_or_none(date_string: str, format: str) -> datetime | None:
        try:
            return datetime.strptime(date_string, format)
        except ValueError:
            return None

    @staticmethod
    def parse_datetime(date_string: str | None) -> datetime | None:
        if not date_string:
            return None

        return ModuleHelper.strptime_or_none(date_string, "%Y-%m-%d %H:%M:%S")

    @staticmethod
    def parse_bool(value: bool | int | str | None) -> bool:
        return value in (True, "1", "yes")

    @staticmethod
    def parse_widget_data(html: str, widget: str) -> dict:
        try:
            widget_data = html.split(f".{widget}(", 1)[1].lstrip()
            return json.JSONDecoder().raw_decode(widget_data)[0]
        except (IndexError, json.JSONDecodeError):
            raise MissingDataException(f"Edupage didn't return any {widget} data.")

    @staticmethod
    def assert_successful_response(response: requests.Response):
        if response.status_code != 200:
            raise RequestError(
                f"Edupage returned an error: status={response.status_code}"
            )

        path = urllib.parse.urlparse(response.url).path
        if path == "/login" or path.startswith("/login/"):
            raise ExpiredSessionException("Expired session, try logging in again!")

    # Decorators

    """
    Throws NotLoggedInException if someone uses a method with this decorator
    and hasn't logged in yet
    """

    @staticmethod
    def logged_in(method):
        @wraps(method)
        def __impl(self: Module, *method_args, **method_kwargs):
            if not self.edupage.is_logged_in:
                raise NotLoggedInException()

            return method(self, *method_args, **method_kwargs)

        return __impl

    @staticmethod
    def online_lesson(method):
        @wraps(method)
        def __impl(self, *method_args, **method_kwargs):
            if self.online_lesson_link is None:
                raise NotAnOnlineLessonError()
            return method(self, *method_args, **method_kwargs)

        return __impl

    """
    Throws NotParentException if someone uses a method with this decorator
    and is not using a parent account
    """

    @staticmethod
    def is_parent(method):
        @wraps(method)
        def __impl(self: Module, *method_args, **method_kwargs):
            if "Rodic" not in self.edupage.get_user_id():
                raise NotParentException()

            return method(self, *method_args, **method_kwargs)

        return __impl
