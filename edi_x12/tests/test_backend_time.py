"""The backend's time zone: the dates of every file depend on it."""

from datetime import date, datetime

from odoo.exceptions import UserError
from odoo.tests.common import TransactionCase


class TestBackendTime(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        backend_type = cls.env["edi.backend.type"].create(
            {"name": "X12 time test", "code": "x12_time_test"}
        )
        cls.backend = cls.env["edi.backend"].create(
            {
                "name": "X12 time test",
                "backend_type_id": backend_type.id,
                "x12_timezone": "America/Toronto",
            }
        )

    def test_a_moment_is_read_in_the_backend_time_zone(self):
        local = self.backend.x12_local(datetime(2026, 12, 11, 2, 30))
        self.assertEqual(local.replace(tzinfo=None), datetime(2026, 12, 10, 21, 30))
        self.assertEqual(local.utcoffset().total_seconds(), -5 * 3600)

    def test_midnight_follows_daylight_saving_time(self):
        winter = self.backend.x12_stored_local_midnight(date(2026, 1, 15))
        summer = self.backend.x12_stored_local_midnight(date(2026, 7, 15))
        self.assertEqual(winter, datetime(2026, 1, 15, 5, 0))
        self.assertEqual(summer, datetime(2026, 7, 15, 4, 0))

    def test_no_zone_is_guessed(self):
        """Not the company's, not the user's, not UTC: a wrong one goes unnoticed."""
        self.env.user.tz = "America/Toronto"
        self.backend.x12_timezone = False
        with self.assertRaisesRegex(UserError, "time zone"):
            self.backend.x12_local(datetime(2026, 12, 11, 2, 30))
