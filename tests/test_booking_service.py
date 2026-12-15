import json
import os
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "booking-service"))

from booking_service import BookingService  # noqa: E402


class BookingServiceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmpdir = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.tmpdir.name, "test_bookings.db")
        os.environ["BOOKING_DB_PATH"] = self.db_path

    def tearDown(self) -> None:
        os.environ.pop("BOOKING_DB_PATH", None)
        self.tmpdir.cleanup()

    def test_list_resources_and_cost(self) -> None:
        all_resources = json.loads(BookingService.list_resources())
        self.assertGreaterEqual(len(all_resources), 4)

        rooms = json.loads(BookingService.list_resources("meeting_room"))
        self.assertTrue(all(r["category"] == "meeting_room" for r in rooms))
        self.assertEqual(len(rooms), 2)

        cost = BookingService.calculate_booking_cost("room-atlas", "09:00", "11:30")
        self.assertEqual(cost, 187.5)

    def test_create_conflict_reschedule_and_cancel_flow(self) -> None:
        created = json.loads(
            BookingService.create_booking(
                resource_id="room-atlas",
                customer_name="Anju Jangra",
                customer_email="Anju@example.com",
                booking_date="2026-12-20",
                start_time="10:00",
                end_time="12:00",
                purpose="AI Workshop Planning",
            )
        )
        self.assertEqual(created["status"], "CONFIRMED")
        self.assertEqual(created["total_cost"], 150.0)
        self.assertEqual(created["customer_email"], "anju@example.com")

        self.assertFalse(
            BookingService.is_slot_available("room-atlas", "2026-12-20", "11:00", "13:00")
        )
        avail = json.loads(
            BookingService.check_availability("room-atlas", "2026-12-20", "11:00", "13:00")
        )
        self.assertFalse(avail["is_available"])
        self.assertEqual(avail["booked_slots"], ["10:00-12:00"])

        with self.assertRaises(ValueError):
            BookingService.create_booking(
                resource_id="room-atlas",
                customer_name="Bob",
                customer_email="bob@example.com",
                booking_date="2026-12-20",
                start_time="11:00",
                end_time="13:00",
                purpose="Conflict Test",
            )

        rescheduled = json.loads(
            BookingService.reschedule_booking(
                created["booking_id"], "2026-12-20", "14:00", "15:00"
            )
        )
        self.assertEqual(rescheduled["total_cost"], 75.0)
        self.assertEqual(rescheduled["start_time"], "14:00")

        fetched = json.loads(BookingService.get_booking(created["booking_id"]))
        self.assertEqual(fetched["end_time"], "15:00")

        listed = json.loads(
            BookingService.list_bookings(customer_email="anju@example.com", status="CONFIRMED")
        )
        self.assertEqual(len(listed), 1)

        cancelled = json.loads(BookingService.cancel_booking(created["booking_id"], "Moved online"))
        self.assertTrue(cancelled["success"])
        self.assertEqual(cancelled["status"], "CANCELLED")

        self.assertTrue(
            BookingService.is_slot_available("room-atlas", "2026-12-20", "14:00", "15:00")
        )


if __name__ == "__main__":
    unittest.main()
