import json
import unittest
from datetime import date, datetime
from unittest.mock import Mock

from edupage_api import Edupage
from edupage_api.exceptions import MissingDataException, RequestError

# Invented data in the shape of the attendance page and its gcall response.
PAGE = '<script>ASC.gpid="1000";x.src="/gcall?gpid=1000&gsh=abcd1234";</script>'

NOTES = [
    {
        "datefrom": "2026-10-05",
        "dateto": "2026-10-06",
        "periodfrom": "1",
        "periodto": "6",
        "note": "Flu",
        "late_count": "",
        "studentabsent_typeid": "-7",
        "subjectid": "",
        "changed": "2026-10-07 08:15:00",
        "changedby": "Jana Testova",
        "year": 2026,
        "subId": "note0001",
        "user": "Student-1",
        "date": "2026-10-07",
        "status": "accepted",
        "status_text": "Accepted by Jana Testova",
        "when": "2026-10-05",
        "when_text": "5. 10.(1 - 6)",
    },
    {
        "datefrom": "2026-11-02",
        "dateto": "2026-11-02",
        "periodfrom": "",
        "periodto": "",
        "note": "",
        "studentabsent_typeid": "",
        "changed": "",
        "subId": "note0002",
        "status": "",
    },
]


def gcall_response(rows, absence_types):
    return (
        'JS:var gi1=document.getElementById("gip1001").ASC_gjsc;'
        f'gi1.fill({{"subjects":{{}},"studentabsent_types":{json.dumps(absence_types)}}});'
        f"gi1.dt.ASC_setRows({json.dumps(rows)});gi1.setHeader();"
    )


class ExcuseNotesTests(unittest.TestCase):
    def setUp(self):
        self.api = Edupage()
        self.api.is_logged_in = True
        self.api.subdomain = "example"
        self.api.session = Mock()
        self.api.session.get.return_value.text = PAGE

    def respond(self, text):
        self.api.session.post.return_value.text = text

    def test_parses_notes(self):
        self.respond(gcall_response(NOTES, {"-7": {"id": -7, "name": "Illness", "short": "I", "color": "#f00"}}))

        flu, empty = self.api.get_excuse_notes()

        self.assertEqual(flu.note_id, "note0001")
        self.assertEqual(flu.date_from, date(2026, 10, 5))
        self.assertEqual(flu.date_to, date(2026, 10, 6))
        self.assertEqual((flu.period_from, flu.period_to), (1, 6))
        self.assertEqual(flu.reason, "Flu")
        self.assertEqual(flu.absence_type_id, "-7")
        self.assertEqual(flu.absence_type_name, "Illness")
        self.assertEqual(flu.status, "accepted")
        self.assertEqual(flu.changed, datetime(2026, 10, 7, 8, 15))
        self.assertEqual(flu.changed_by, "Jana Testova")

        self.assertIsNone(empty.period_from)
        self.assertIsNone(empty.reason)
        self.assertIsNone(empty.absence_type_id)
        self.assertIsNone(empty.absence_type_name)
        self.assertIsNone(empty.status)
        self.assertIsNone(empty.changed)

    def test_sends_next_gpid(self):
        self.respond(gcall_response([], {}))

        self.assertEqual(self.api.get_excuse_notes(), [])

        data = self.api.session.post.call_args.kwargs["data"]
        self.assertEqual(data["gpid"], "1001")
        self.assertEqual(data["gsh"], "abcd1234")
        self.assertEqual(data["action"], "ospravedlnenky")

    def test_empty_array_codebook(self):
        self.respond(gcall_response(NOTES[:1], []))

        (note,) = self.api.get_excuse_notes()

        self.assertEqual(note.absence_type_id, "-7")
        self.assertIsNone(note.absence_type_name)

    def test_malformed_note_is_skipped(self):
        self.respond(gcall_response([{"subId": "broken"}, NOTES[0]], {}))

        notes = self.api.get_excuse_notes()

        self.assertEqual([n.note_id for n in notes], ["note0001"])

    def test_error_response_raises(self):
        self.respond("Error1234 - undefined")

        with self.assertRaises(RequestError):
            self.api.get_excuse_notes()

    def test_page_without_gpid_raises(self):
        self.api.session.get.return_value.text = "<html>login</html>"

        with self.assertRaises(MissingDataException):
            self.api.get_excuse_notes()


if __name__ == "__main__":
    unittest.main()
