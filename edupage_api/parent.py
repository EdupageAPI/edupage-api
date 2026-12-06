from dataclasses import dataclass
from html import unescape
from urllib.parse import urlparse

from edupage_api.exceptions import (
    InvalidChildException,
    InvalidSchoolException,
    MissingDataException,
)
from edupage_api.login_session import LoginSession
from edupage_api.module import Module, ModuleHelper
from edupage_api.people import EduAccount


@dataclass
class SchoolChild:
    person_id: int
    name: str
    subdomain: str


@dataclass
class SchoolAccount:
    subdomain: str
    is_current: bool
    children: list[SchoolChild]
    rid: str


class Parent(Module):
    @staticmethod
    def __parse_school_accounts(html: str) -> list[SchoolAccount]:
        # The "My profile" page looks like this:
        # <div class="account-box [selected] box-ok"> ... Deti: <ul class="circles">
        #   <li> <CHILD_NAME> · <a class="account-childPasswordBtn" data-uid="<CHILD_ID>" ...>...</a></li>
        # </ul> ... <a class="removeEdupageBtn" data-rowid="edupage;subdomain;username;Rodic" data-edupage="subdomain" ...>
        accounts = []

        for box in html.split('<div class="account-box ')[1:]:
            class_attr = box.split('"', 1)[0]

            try:
                subdomain = box.split('data-edupage="', 1)[1].split('"', 1)[0]
                rid = unescape(box.split('data-rowid="', 1)[1].split('"', 1)[0])
            except IndexError:
                continue

            children = []

            if '<ul class="circles">' in box:
                children_html = box.split('<ul class="circles">', 1)[1].split(
                    "</ul>", 1
                )[0]

                for item in children_html.split("<li>")[1:]:
                    try:
                        person_id = int(item.split('data-uid="', 1)[1].split('"', 1)[0])
                    except (IndexError, ValueError):
                        continue

                    name = unescape(item.split("<a", 1)[0]).strip().rstrip("·").strip()
                    children.append(SchoolChild(person_id, name, subdomain))

            is_current = "selected" in class_attr.split()
            accounts.append(SchoolAccount(subdomain, is_current, children, rid))

        return accounts

    @ModuleHelper.logged_in
    @ModuleHelper.is_parent
    def get_school_accounts(self) -> list[SchoolAccount]:
        url = f"https://{self.edupage.subdomain}.edupage.org/portal/"
        params = {
            "cmd": "MyAccount",
            "barNoSkin": 1,
            "ebuid": self.edupage.get_user_id(),
        }
        response = self.edupage.session.get(url, params=params)

        accounts = Parent.__parse_school_accounts(response.text)
        if not accounts:
            raise MissingDataException("EduPage didn't return any school accounts.")

        return accounts

    def get_children(self) -> list[SchoolChild]:
        return [
            child for school in self.get_school_accounts() for child in school.children
        ]

    def get_selected_child(self) -> SchoolChild | None:
        selected_child_id = self.edupage._selected_child_id

        return next(
            (
                child
                for school in self.get_school_accounts()
                if school.is_current
                for child in school.children
                if child.person_id == selected_child_id
            ),
            None,
        )

    @ModuleHelper.logged_in
    @ModuleHelper.is_parent
    def switch_to_child(self, child: SchoolChild | EduAccount | int):
        if (
            isinstance(child, SchoolChild)
            and child.subdomain.lower() != self.edupage.subdomain.lower()
        ):
            self.switch_to_school(child.subdomain)

        if isinstance(child, (SchoolChild, EduAccount)):
            child_id = child.person_id
        else:
            child_id = child

        params = {"studentid": child_id}

        url = f"https://{self.edupage.subdomain}.edupage.org/login/switchchild"
        response = self.edupage.session.get(url, params=params)

        if response.text != "OK":
            raise InvalidChildException(
                f"{response.text}: Invalid child selected! (not your child?)"
            )

        # Edupage sends different data (dbi, dp, ...) for each child
        user_url = f"https://{self.edupage.subdomain}.edupage.org/user"
        user_page = self.edupage.session.get(user_url)
        LoginSession(self.edupage).parse_login_data(user_page.text)

        self.edupage._selected_child_id = int(child_id)

    @ModuleHelper.logged_in
    @ModuleHelper.is_parent
    def switch_to_school(self, school: SchoolAccount | str):
        if not isinstance(school, SchoolAccount):
            school = next(
                (
                    account
                    for account in self.get_school_accounts()
                    if account.subdomain.lower() == school.lower()
                ),
                None,
            )
            if school is None:
                raise InvalidSchoolException(
                    "Can't switch schools: this account has no access to that school."
                )

        params = {"rid": school.rid}

        url = f"https://{self.edupage.subdomain}.edupage.org/login/edupageChange"
        response = self.edupage.session.get(url, params=params)

        if (
            "EdupageLoginFailed" in response.url
            or urlparse(response.url).hostname
            != f"{school.subdomain.lower()}.edupage.org"
        ):
            raise InvalidSchoolException(
                f"Can't switch to {school.subdomain}: Edupage refused the switch."
            )

        LoginSession(self.edupage).parse_login_data(response.text)
        self.edupage.subdomain = school.subdomain
