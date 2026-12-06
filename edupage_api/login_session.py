import json
from json import JSONDecodeError
from typing import Optional

from edupage_api.compression import RequestData
from edupage_api.exceptions import (
    BadCredentialsException,
    Base64DecodeError,
    MissingDataException,
)
from edupage_api.module import Module, ModuleHelper


class LoginSession(Module):
    """Session handling shared by `Login` and `TwoFactorLogin`."""

    @staticmethod
    def parse_rpc_response(text: str) -> dict | None:
        if not text:
            return None

        try:
            decoded = RequestData.decode_response(text)
            return json.loads(decoded)
        except (Base64DecodeError, TypeError, JSONDecodeError):
            return None

    def parse_login_data(self, data: str):
        try:
            json_string = (
                data.split("userhome(", 1)[1]
                .rsplit(");", 2)[0]
                .replace("\t", "")
                .replace("\n", "")
                .replace("\r", "")
            )
        except IndexError:
            raise BadCredentialsException("EduPage did not return login data")

        self.edupage.data = json.loads(json_string)
        self.edupage.is_logged_in = True

        try:
            self.edupage.gsec_hash = data.split('ASC.gsechash="', 1)[1].split('"', 1)[0]
        except IndexError:
            self.edupage.gsec_hash = None

        try:
            self.edupage.school_settings = ModuleHelper.parse_inline_json(
                data, "ASC.req_props="
            )
        except (MissingDataException, JSONDecodeError):
            self.edupage.school_settings = None

        # Edupage always has one of a parent's children selected, even right after
        # logging in or switching schools
        if "Rodic" in self.edupage.data.get("userid", ""):
            self.edupage._selected_child_id = LoginSession.__parse_logged_child(data)
        else:
            self.edupage._selected_child_id = None

    @staticmethod
    def __parse_logged_child(data: str) -> int | None:
        try:
            value = data.split('"loggedChild":', 1)[1].split(",", 1)[0]
            return int(value.split("}", 1)[0])
        except (IndexError, ValueError):
            return None

    def logout(self):
        if self.edupage.is_logged_in:
            self.edupage.session.post(
                f"https://{self.edupage.subdomain}.edupage.org/login/logout.php"
            )

        self.edupage.session.cookies.clear()
        self.edupage.data = None
        self.edupage.is_logged_in = False
        self.edupage.subdomain = None
        self.edupage.gsec_hash = None
        self.edupage.school_settings = None
        self.edupage.username = None
        self.edupage._selected_child_id = None

    def reload_data(self, subdomain: str, session_id: str, username: str):
        request_url = f"https://{subdomain}.edupage.org/user"

        # Only send the session cookie to this school's subdomain
        self.edupage.session.cookies.set(
            "PHPSESSID", session_id, domain=f"{subdomain}.edupage.org"
        )

        response = self.edupage.session.get(request_url)

        try:
            self.parse_login_data(response.content.decode())
            self.edupage.subdomain = subdomain
            self.edupage.username = username
        except (TypeError, JSONDecodeError) as e:
            raise BadCredentialsException(f"Invalid session id: {e}")
