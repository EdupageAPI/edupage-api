import json
from dataclasses import dataclass
from datetime import date, datetime
from itertools import takewhile

from edupage_api.exceptions import MissingDataException, RequestError
from edupage_api.module import Module, ModuleHelper


@dataclass
class EduExcuseNote:
    note_id: str
    date_from: date
    date_to: date
    period_from: int | None
    period_to: int | None
    reason: str | None
    absence_type_id: str | None
    absence_type_name: str | None
    # e.g. "accepted"
    status: str | None
    status_text: str | None
    changed: datetime | None
    changed_by: str | None


class ExcuseNotes(Module):
    def __get_response(self) -> str:
        page_url = f"https://{self.edupage.subdomain}.edupage.org/dashboard/eb.php?mode=attendance"
        page = self.edupage.session.get(page_url).text

        # The page has both `gpid=123&gsh=abc"` and `gpid="123";`
        try:
            gpid = "".join(takewhile(str.isdigit, page.split("gpid=")[1].lstrip('"')))
            gsh = page.split("gsh=")[1].split('"')[0]
        except IndexError:
            raise MissingDataException("The attendance page has no gpid or gsh.")
        if gpid == "":
            raise MissingDataException("The attendance page has no gpid.")

        # The excuse notes dialog is loaded by the next page id (gpid + 1)
        response = self.edupage.session.post(
            f"https://{self.edupage.subdomain}.edupage.org/gcall",
            data={
                "gpid": str(int(gpid) + 1),
                "gsh": gsh,
                "action": "ospravedlnenky",
                "_LJSL": "4100",
            },
        )
        return response.text

    @staticmethod
    def __decode_after(text: str, marker: str, opening: str):
        start = text.index(opening, text.index(marker))
        return json.JSONDecoder().raw_decode(text, start)[0]

    @staticmethod
    def __parse_rows(response: str) -> tuple[list, dict]:
        # The response is JavaScript that builds the dialog, e.g.
        # `JS:var gi1=...;gi2.dt.ASC_setRows([{"datefrom":"2026-10-05",...}]);...`
        if "ASC_setRows(" not in response:
            raise RequestError(f"Edupage returned an unexpected response: {response[:100]}")

        rows = ExcuseNotes.__decode_after(response, "ASC_setRows(", "[")

        absence_types = {}
        if '"studentabsent_types"' in response:
            start = response.index(":", response.index('"studentabsent_types"')) + 1
            absence_types = json.JSONDecoder().raw_decode(response[start:].lstrip())[0]

        # Edupage sends an empty array instead of an empty object
        if not isinstance(rows, list):
            rows = []
        if not isinstance(absence_types, dict):
            absence_types = {}

        return rows, absence_types

    @staticmethod
    def __empty_to_none(value: str | None) -> str | None:
        return None if value == "" else value

    @staticmethod
    def __parse_note(row: dict, absence_types: dict) -> EduExcuseNote:
        type_id = ExcuseNotes.__empty_to_none(row.get("studentabsent_typeid"))
        absence_type = absence_types.get(str(type_id), {}) if type_id is not None else {}

        changed = ExcuseNotes.__empty_to_none(row.get("changed"))

        return EduExcuseNote(
            note_id=row["subId"],
            date_from=date.fromisoformat(row["datefrom"]),
            date_to=date.fromisoformat(row["dateto"]),
            period_from=ModuleHelper.parse_int(row.get("periodfrom", "")),
            period_to=ModuleHelper.parse_int(row.get("periodto", "")),
            reason=ExcuseNotes.__empty_to_none(row.get("note")),
            absence_type_id=None if type_id is None else str(type_id),
            absence_type_name=absence_type.get("name"),
            status=ExcuseNotes.__empty_to_none(row.get("status")),
            status_text=ExcuseNotes.__empty_to_none(row.get("status_text")),
            changed=None if changed is None else datetime.fromisoformat(changed),
            changed_by=ExcuseNotes.__empty_to_none(row.get("changedby")),
        )

    @ModuleHelper.logged_in
    def get_excuse_notes(self) -> list[EduExcuseNote]:
        rows, absence_types = ExcuseNotes.__parse_rows(self.__get_response())

        notes = []
        for row in rows:
            try:
                notes.append(ExcuseNotes.__parse_note(row, absence_types))
            except (KeyError, TypeError, ValueError):
                # One malformed note shouldn't hide the others
                continue
        return notes
