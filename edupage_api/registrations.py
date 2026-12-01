import json
from dataclasses import dataclass
from datetime import datetime
from enum import Enum
from urllib.parse import parse_qs, urlsplit

from requests import Response

from edupage_api.exceptions import MissingDataException
from edupage_api.module import Module, ModuleHelper


class AllowedParticipants(str, Enum):
    STUDENTS = "0"
    STUDENTS_WITH_PARENT_CONFIRMATION = "1"
    PARENTS_AND_ADULT_STUDENTS = "2"
    PARENTS = "3"
    STUDENTS_HIDDEN_FROM_PARENTS = "4"


class RegistrationSelectionStatus(str, Enum):
    CONFIRMED = "ok"
    RESERVED = "reserved"
    ANSWERED = "answered"


@dataclass
class RegistrationSelection:
    target_id: str
    status: RegistrationSelectionStatus | None
    answers: dict | list | None
    parent_confirmed_at: datetime | None
    reserved_until: datetime | None


@dataclass
class RegistrationTarget:
    target_id: str
    name: str

    # EduPage's JSON of the question, if this target is a question of a survey
    question: dict | None

    min_users: int | None
    max_users: int | None
    confirmed_count: int | None
    reserved_count: int | None


@dataclass
class Registration:
    registration_id: str
    name: str
    note: str | None
    opens_at: datetime | None
    closes_at: datetime | None
    is_active: bool
    can_vote: bool
    is_parent_confirmed: bool
    allowed_participants: AllowedParticipants | None
    targets: list[RegistrationTarget]
    selections: list[RegistrationSelection]


@dataclass
class RegistrationHistory:
    registration_id: str
    name: str
    timestamp: datetime | None


class Registrations(Module):
    def __request(self, params: dict, data: dict | None = None) -> Response:
        request_url = f"https://{self.edupage.subdomain}.edupage.org/signin/"
        response = self.edupage.session.post(request_url, params=params, data=data)

        ModuleHelper.assert_successful_response(response)
        return response

    def __get_form_id(self) -> str:
        page = self.__request({"cmd": "SigninHome"}).text
        form_url = ModuleHelper.parse_widget_data(page, "signinHome").get("formurl", "")

        form_params = parse_qs(urlsplit(form_url).query)
        if "jwid" not in form_params:
            raise MissingDataException("EduPage didn't return a form id.")

        return form_params["jwid"][0]

    def __get_view_items(self, view: str, items_key: str) -> list[dict]:
        params = {
            "cmd": "SigninHome",
            "jwid": self.__get_form_id(),
            "akcia": "getData",
        }
        response = self.__request(params, {"pohlad": view})

        try:
            return response.json()[items_key]
        except (ValueError, KeyError, TypeError):
            raise MissingDataException(f"EduPage didn't return any {items_key}.")

    def __parse_allowed_participants(self, action: dict) -> AllowedParticipants | None:
        settings = action.get("data")
        if not isinstance(settings, dict):
            return None

        return ModuleHelper.parse_enum(
            str(settings.get("parents_block")), AllowedParticipants
        )

    def __parse_count(self, count: int | str | None) -> int | None:
        return None if count in (None, "") else int(count)

    def __parse_question(self, target: dict) -> dict | None:
        target_data = target.get("data")
        if not isinstance(target_data, dict) or target_data.get("type") != "card":
            return None

        return target_data.get("content")

    def __parse_target(self, target: dict) -> RegistrationTarget:
        return RegistrationTarget(
            str(target.get("targetid")),
            target.get("name"),
            self.__parse_question(target),
            self.__parse_count(target.get("min_users")),
            self.__parse_count(target.get("max_users")),
            self.__parse_count(target.get("confirmed_count")),
            self.__parse_count(target.get("reserved_count")),
        )

    def __parse_answers(self, answers: str | dict | list | None) -> dict | list | None:
        if not answers:
            return None

        return json.loads(answers) if isinstance(answers, str) else answers

    def __parse_selection(
        self, target_id: str, selection: dict
    ) -> RegistrationSelection:
        return RegistrationSelection(
            target_id,
            ModuleHelper.parse_enum(selection.get("stav"), RegistrationSelectionStatus),
            self.__parse_answers(selection.get("answers")),
            ModuleHelper.parse_datetime(selection.get("parent_confirmed")),
            ModuleHelper.parse_datetime(selection.get("reserved_till")),
        )

    def __parse_registration(self, data: dict) -> Registration:
        action = data.get("actionData")
        if not action:
            raise MissingDataException("EduPage didn't return the registration.")

        targets = action.get("targets")
        if targets is None:
            targets = []

        # EduPage serialises empty objects as []
        selections = data.get("selection")
        if not isinstance(selections, dict):
            selections = {}

        return Registration(
            str(action.get("actionid")),
            action.get("name"),
            action.get("note"),
            ModuleHelper.parse_datetime(action.get("time_from")),
            ModuleHelper.parse_datetime(action.get("time_to")),
            ModuleHelper.parse_bool(action.get("active")),
            ModuleHelper.parse_bool(data.get("votable")),
            ModuleHelper.parse_bool(data.get("parentConfirmed")),
            self.__parse_allowed_participants(action),
            [self.__parse_target(target) for target in targets],
            [
                self.__parse_selection(target_id, selection)
                for target_id, selection in selections.items()
            ],
        )

    @ModuleHelper.logged_in
    def get_registrations(self) -> list[Registration]:
        actions = self.__get_view_items("openableActions", "actions")
        registration_ids = dict.fromkeys(str(action["actionid"]) for action in actions)

        return [
            self.get_registration(registration_id)
            for registration_id in registration_ids
        ]

    @ModuleHelper.logged_in
    def get_registration(self, registration_id: str) -> Registration:
        params = {"cmd": "SigninActionPlayer", "actionid": registration_id}
        page = self.__request(params).text

        return self.__parse_registration(
            ModuleHelper.parse_widget_data(page, "signinactionplayer")
        )

    @ModuleHelper.logged_in
    def get_registration_history(self) -> list[RegistrationHistory]:
        return [
            RegistrationHistory(
                str(item.get("actionid")),
                item.get("action_name"),
                ModuleHelper.parse_datetime(item.get("timestamp")),
            )
            for item in self.__get_view_items("history", "history")
        ]
