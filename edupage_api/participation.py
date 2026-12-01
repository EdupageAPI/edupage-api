from html.parser import HTMLParser
from urllib.parse import parse_qs, urlsplit
from zoneinfo import ZoneInfo

from edupage_api.exceptions import (
    ExpiredSessionException,
    RequestError,
)
from edupage_api.module import Module


class _HTML(HTMLParser):
    def __init__(self, text):
        super().__init__()
        self.scripts = []
        self._script = None
        self.feed(text)

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "script" and not attrs.get("src"):
            self._script = []

    def handle_data(self, data):
        if self._script is not None:
            self._script.append(data)

    def handle_endtag(self, tag):
        if tag == "script" and self._script is not None:
            self.scripts.append("".join(self._script))
            self._script = None


class ParticipationModule(Module):
    """Read operations in the currently selected account/child context.

    EduPage local timestamps use ``timezone_name`` (default Europe/Prague).
    Callers with schools in another timezone must pass that school's timezone.
    """

    def __init__(self, edupage, timezone_name="Europe/Prague"):
        super().__init__(edupage)
        ZoneInfo(timezone_name)  # Validate before any request.
        self.timezone = timezone_name

    def _request(self, path, data=None):
        parts = urlsplit(path)
        if parts.scheme or parts.netloc or parts.path not in ("/signin/", "/calendar/"):
            raise ValueError("Unexpected EduPage read endpoint")
        query = parse_qs(parts.query, keep_blank_values=True)
        if query.get("cmd", [None])[0] not in (
            "SigninHome",
            "SigninActionPlayer",
            "KonzultacneHodinyScheduler",
            "KonzultacneHodinyVisit",
        ) or any(k.startswith("ak_") for k in query):
            raise ValueError("Unexpected EduPage read command")
        if any(action != "getData" for action in query.get("akcia", [])):
            raise ValueError("Only read actions are supported")
        response = self.edupage.session.post(
            f"https://{self.edupage.subdomain}.edupage.org{path}", data=data or {}
        )
        if response.status_code != 200:
            raise RequestError(f"EduPage returned HTTP {response.status_code}")
        # Shared headers/dialogs may contain password inputs on logged-in pages.
        # Only the final URL path, not arbitrary HTML or query text, is evidence
        # of an authentication redirect. Missing module bootstrap stays a data error.
        if urlsplit(response.url).path.rstrip("/") == "/login" or urlsplit(response.url).path.startswith("/login/"):
            raise ExpiredSessionException("EduPage session expired")
        return response
