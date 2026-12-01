import time
from urllib.parse import parse_qs, urlsplit

from requests import RequestException, Response

from edupage_api.consultations import (
    ConsultationReservation,
    Consultations,
    ConsultationSlot,
    ConsultationSlotStatus,
)
from edupage_api.exceptions import (
    AlreadyReservedException,
    ConsultationClosedException,
    ConsultationException,
    ConsultationSlotNotFoundException,
    ConsultationSlotTakenException,
    ExpiredSessionException,
    MissingDataException,
    RequestError,
    ReservationNotFoundException,
    UncertainReservationException,
)
from edupage_api.module import Module, ModuleHelper


class ConsultationBooking(Module):
    def __get_current_slot(self, slot: ConsultationSlot) -> ConsultationSlot | None:
        page = Consultations(self.edupage).get_slots_page(slot.consultation_id)
        current_slots = Consultations(self.edupage).parse_slots(
            page, slot.consultation_id
        )

        return self.__find_slot(slot, current_slots)

    def __find_slot(
        self, slot: ConsultationSlot, slots: list[ConsultationSlot]
    ) -> ConsultationSlot | None:
        return next((s for s in slots if s.timestamp == slot.timestamp), None)

    def __assert_bookable(
        self, slot: ConsultationSlot, current_slots: list[ConsultationSlot]
    ):
        if any(current_slot.is_own for current_slot in current_slots):
            raise AlreadyReservedException(
                "You already have a reservation in this consultation."
            )

        current_slot = self.__find_slot(slot, current_slots)
        if current_slot is None:
            raise ConsultationSlotNotFoundException("The slot doesn't exist anymore.")

        if current_slot.status != ConsultationSlotStatus.FREE:
            raise ConsultationSlotTakenException("The slot isn't free.")

        if current_slot.is_closed:
            raise ConsultationClosedException("The slot is closed.")

    def __parse_form_id(self, page: str) -> str:
        # The page's script books a slot like this:
        # $j.post('\/calendar\/?jwid=<FORM_ID>\u0026asDialog=1&akcia=rezervuj', ...)
        before_action, _, after_action = page.partition("&akcia=rezervuj'")
        form_url = before_action.rpartition("$j.post('")[2].replace("\\u0026", "&")
        form_params = parse_qs(urlsplit(form_url).query)

        if not after_action or "jwid" not in form_params:
            raise MissingDataException("Edupage didn't return a form id.")

        return form_params["jwid"][0]

    def __write(
        self, action: str, form_id: str, data: dict, visit_id: str | None = None
    ) -> Response:
        request_url = f"https://{self.edupage.subdomain}.edupage.org/calendar/"
        params = {
            "cmd": "KonzultacneHodinyVisit",
            "jwid": form_id,
            "asDialog": "1",
            "akcia": action,
        }

        try:
            response = self.edupage.session.post(request_url, params=params, data=data)
            ModuleHelper.assert_successful_response(response)
        except (RequestException, RequestError) as e:
            raise UncertainReservationException(
                f"Edupage may or may not have processed the request: {e}", visit_id
            )

        return response

    def __assert_not_rejected(self, response: Response):
        try:
            data = response.json()
        except ValueError:
            return

        if isinstance(data, dict) and data.get("status", "ok") != "ok":
            raise ConsultationException(f"Edupage rejected the request: {data}")

    def __parse_write_response(self, response: Response) -> dict:
        self.__assert_not_rejected(response)

        try:
            data = response.json()
        except ValueError:
            data = None

        if not isinstance(data, dict) or "status" not in data:
            raise UncertainReservationException("Edupage's response wasn't recognized.")

        return data

    def __hold_slot(self, slot: ConsultationSlot, form_id: str) -> str:
        data = {"konzultaciaid": slot.consultation_id, "cas": str(slot.timestamp)}
        response = self.__parse_write_response(self.__write("rezervuj", form_id, data))

        visit = response.get("data")
        if not isinstance(visit, dict) or not visit.get("visitid"):
            raise UncertainReservationException("Edupage didn't return a visit id.")

        return str(visit["visitid"])

    def __is_booked(self, slot: ConsultationSlot, visit_id: str) -> bool:
        current_slot = self.__get_current_slot(slot)

        return (
            current_slot is not None
            and current_slot.is_own
            and current_slot.visit_id == visit_id
            and current_slot.status == ConsultationSlotStatus.RESERVED
        )

    def __is_cancelled(self, slot: ConsultationSlot) -> bool:
        current_slot = self.__get_current_slot(slot)

        # A missing slot doesn't mean that the reservation was cancelled
        return current_slot is not None and not current_slot.is_own

    @ModuleHelper.logged_in
    def book_slot(self, slot: ConsultationSlot) -> ConsultationReservation:
        if slot.timestamp <= time.time():
            raise ConsultationClosedException("The slot is in the past.")

        page = Consultations(self.edupage).get_slots_page(slot.consultation_id)
        current_slots = Consultations(self.edupage).parse_slots(
            page, slot.consultation_id
        )
        self.__assert_bookable(slot, current_slots)

        form_id = self.__parse_form_id(page)
        visit_id = self.__hold_slot(slot, form_id)

        try:
            self.__parse_write_response(
                self.__write("confirm", form_id, {"visitids": visit_id})
            )
            is_booked = self.__is_booked(slot, visit_id)
        except (
            ConsultationException,
            ExpiredSessionException,
            MissingDataException,
            RequestError,
            RequestException,
            UncertainReservationException,
            ValueError,
        ) as e:
            raise UncertainReservationException(
                f"The slot is held, but it may not be confirmed: {e}", visit_id
            )

        if not is_booked:
            raise UncertainReservationException(
                "The slot is held, but Edupage doesn't show it as booked.", visit_id
            )

        return ConsultationReservation(slot.consultation_id, slot.starts_at, visit_id)

    @ModuleHelper.logged_in
    def cancel_reservation(self, reservation: ConsultationReservation):
        consultation_id = reservation.consultation_id
        visit_id = reservation.visit_id

        page = Consultations(self.edupage).get_slots_page(consultation_id)
        slots = Consultations(self.edupage).parse_slots(page, consultation_id)
        own_slots = [slot for slot in slots if slot.is_own]

        # Edupage cancels by consultation, not by reservation
        if visit_id is None or [slot.visit_id for slot in own_slots] != [visit_id]:
            raise ReservationNotFoundException(
                "This isn't your only reservation in the consultation."
            )

        form_id = self.__parse_form_id(page)
        response = self.__write(
            "zrus", form_id, {"konzultaciaid": consultation_id}, visit_id
        )
        self.__assert_not_rejected(response)

        try:
            is_cancelled = self.__is_cancelled(own_slots[0])
        except (
            ExpiredSessionException,
            MissingDataException,
            RequestError,
            RequestException,
            ValueError,
        ) as e:
            raise UncertainReservationException(
                f"The reservation may not be cancelled: {e}", visit_id
            )

        if not is_cancelled:
            raise UncertainReservationException(
                "Edupage doesn't show the reservation as cancelled.", visit_id
            )
