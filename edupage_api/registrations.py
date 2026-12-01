import json
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from urllib.parse import parse_qs, urlencode, urlsplit

from edupage_api.exceptions import MissingDataException
from edupage_api.module import ModuleHelper
from edupage_api.participation import ParticipationModule, _bootstrap, _date, _true


class RegistrationParticipants(str, Enum):
    STUDENTS = "0"
    STUDENTS_WITH_PARENT_CONFIRMATION = "1"
    PARENTS_AND_ADULT_STUDENTS = "2"
    PARENTS = "3"
    STUDENTS_HIDDEN_FROM_PARENTS = "4"


@dataclass
class RegistrationSelection:
    target_id: str
    status: str
    answers: object = None
    parent_confirmed_at: datetime | None = None
    reserved_until: datetime | None = None


@dataclass
class RegistrationTarget:
    target_id: str
    name: str
    question: object = None
    minimum: int | None = None
    maximum: int | None = None
    confirmed_count: int | None = None
    reserved_count: int | None = None


@dataclass
class Registration:
    action_id: str
    name: str
    note: str = ""
    opens_at: datetime | None = None
    closes_at: datetime | None = None
    active: bool = False
    votable: bool = False
    parent_confirmed: bool = False
    targets: list[RegistrationTarget] = field(default_factory=list)
    selection: list[RegistrationSelection] = field(default_factory=list)
    allowed_participants: RegistrationParticipants | None = None


@dataclass
class RegistrationHistory:
    action_id: str
    name: str
    timestamp: datetime | None


def _number(value):
    return int(value) if value not in (None, "") else None


class Registrations(ParticipationModule):
    def _view(self, path, widget, view):
        bootstrap = _bootstrap(self._request(path).text, widget)
        # Never forward arbitrary URLs/commands from returned JavaScript.
        form = urlsplit(bootstrap["formurl"])
        if form.path != urlsplit(path).path or form.scheme or form.netloc:
            raise MissingDataException("Unexpected EduPage form URL")
        params = parse_qs(form.query)
        jwid = params.get("jwid", [None])[0]
        if not jwid:
            raise MissingDataException("EduPage form identifier missing")
        command = parse_qs(urlsplit(path).query)["cmd"][0]
        query = urlencode({"cmd": command, "jwid": jwid, "akcia": "getData"})
        response = self._request(f"{form.path}?{query}", {"pohlad": view})
        try:
            result = response.json()
        except ValueError as exc:
            raise MissingDataException("Expected EduPage JSON view") from exc
        if not isinstance(result, dict):
            raise MissingDataException("Expected EduPage view object")
        return result

    def __parse_allowed_participants(self, action: dict) -> RegistrationParticipants | None:
        settings = action.get("data")
        if not isinstance(settings, dict):
            return None

        return ModuleHelper.parse_enum(
            str(settings.get("parents_block")), RegistrationParticipants
        )

    @ModuleHelper.logged_in
    def get_registrations(self):
        """List assigned actions, including closed actions; fetch each detail."""
        data = self._view("/signin/?cmd=SigninHome", "signinHome", "openableActions")
        if not isinstance(data.get("actions"), list):
            raise MissingDataException("EduPage actions missing")
        ids = dict.fromkeys(str(r["actionid"]) for r in data["actions"])
        return [self.get_registration(action_id) for action_id in ids]

    @ModuleHelper.logged_in
    def get_registration(self, action_id):
        """Read questions, options and own selections without voting."""
        path = "/signin/?" + urlencode(
            {"cmd": "SigninActionPlayer", "actionid": str(action_id)}
        )
        data = _bootstrap(self._request(path).text, "signinactionplayer")
        row = data["actionData"]
        targets = []
        for target in row.get("targets") or []:
            content = target.get("data") or {}
            targets.append(
                RegistrationTarget(
                    str(target["targetid"]),
                    target.get("name") or "",
                    content.get("content") if content.get("type") == "card" else None,
                    _number(target.get("min_users")),
                    _number(target.get("max_users")),
                    _number(target.get("confirmed_count")),
                    _number(target.get("reserved_count")),
                )
            )
        selections = []
        for target_id, selection in (data.get("selection") or {}).items():
            answers = selection.get("answers")
            if isinstance(answers, str):
                answers = json.loads(answers)
            selections.append(
                RegistrationSelection(
                    str(target_id),
                    selection.get("stav") or "unknown",
                    answers,
                    _date(selection.get("parent_confirmed"), self.timezone),
                    _date(selection.get("reserved_till"), self.timezone),
                )
            )
        return Registration(
            str(row["actionid"]),
            row.get("name") or "",
            row.get("note") or "",
            _date(row.get("time_from"), self.timezone),
            _date(row.get("time_to"), self.timezone),
            _true(row.get("active")),
            _true(data.get("votable")),
            _true(data.get("parentConfirmed")),
            targets,
            selections,
            self.__parse_allowed_participants(row),
        )

    @ModuleHelper.logged_in
    def get_registration_history(self):
        data = self._view("/signin/?cmd=SigninHome", "signinHome", "history")
        if not isinstance(data.get("history"), list):
            raise MissingDataException("EduPage history missing")
        return [
            RegistrationHistory(
                str(r["actionid"]),
                r.get("action_name") or "",
                _date(r.get("timestamp"), self.timezone),
            )
            for r in data["history"]
        ]
