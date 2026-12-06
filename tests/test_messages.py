import json
import unittest
from unittest.mock import MagicMock, patch

from edupage_api import Edupage
from edupage_api.messages import Messages
from edupage_api.people import EduStudent, EduTeacher, Gender


class SendMessageRecipientTests(unittest.TestCase):
    def setUp(self):
        self.api = Edupage()
        self.api.is_logged_in = True
        self.api.subdomain = "test"
        self.api.session = MagicMock()

    def sent_recipients(self, recipients):
        response = json.dumps({"changes": [{"timelineid": "42"}]})
        with patch(
            "edupage_api.messages.RequestData.encode_request_body",
            side_effect=lambda body: body,
        ) as encode, patch(
            "edupage_api.messages.RequestData.decode_response",
            return_value=response,
        ):
            timeline_id = Messages(self.api).send_message(recipients, "hi")

        self.assertEqual(timeline_id, 42)
        return encode.call_args.args[0]["selectedUser"]

    def test_list_of_teachers(self):
        teachers = [
            EduTeacher(1, "A", Gender.MALE, None, "", None),
            EduTeacher(2, "B", Gender.FEMALE, None, "", None),
        ]
        self.assertEqual(self.sent_recipients(teachers), "Teacher1;Teacher2")

    def test_list_of_student_only(self):
        student = EduStudent(3, "C", Gender.MALE, None, None, None)
        student.set_student_only(True)
        self.assertEqual(self.sent_recipients([student]), "StudentOnly3")

    def test_list_of_strings(self):
        self.assertEqual(self.sent_recipients(["Ucitel1", "Student2"]), "Ucitel1;Student2")


if __name__ == "__main__":
    unittest.main()
