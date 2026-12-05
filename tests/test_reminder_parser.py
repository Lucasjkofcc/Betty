import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from betty.reminder_parser import parse_simple_reminder
from betty.skills import agenda


class ReminderParserTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.agenda_file = agenda.AGENDA_FILE
        agenda.AGENDA_FILE = Path(self.temp.name) / "agenda.json"
        self.now = datetime(2026, 12, 5, 18, 30, tzinfo=timezone(timedelta(hours=-3)))

    def tearDown(self):
        agenda.AGENDA_FILE = self.agenda_file
        self.temp.cleanup()

    def test_relative_minute_is_local_and_creates_persistent_reminder(self):
        parsed = parse_simple_reminder(
            "me lembra daqui a 1 minuto tomar agua",
            now=self.now,
        )
        self.assertIsNotNone(parsed)
        self.assertEqual("tomar agua", parsed["title"])
        due = datetime.fromisoformat(parsed["due_at"])
        self.assertEqual(self.now + timedelta(minutes=1), due)

        reminder = agenda.create_reminder(
            parsed["due_at"],
            parsed["recurrence"],
            parsed["title"],
            now=self.now,
        )
        self.assertEqual(reminder["id"], agenda.list_pending_reminders()[0]["id"])

    def test_multiple_relative_units(self):
        five_minutes = parse_simple_reminder(
            "lembra daqui a 5 minutos beber água",
            now=self.now,
        )
        one_hour = parse_simple_reminder(
            "lembrar daqui a 1 hora fazer pausa",
            now=self.now,
        )
        self.assertEqual(
            self.now + timedelta(minutes=5),
            datetime.fromisoformat(five_minutes["due_at"]),
        )
        self.assertEqual(
            self.now + timedelta(hours=1),
            datetime.fromisoformat(one_hour["due_at"]),
        )

    def test_tomorrow_and_today_at_explicit_local_times(self):
        tomorrow = parse_simple_reminder(
            "me lembra amanhã às 20:00 tomar remédio",
            now=self.now,
        )
        today = parse_simple_reminder(
            "lembrar hoje às 20:00 jantar",
            now=self.now,
        )
        self.assertEqual("tomar remédio", tomorrow["title"])
        self.assertEqual(
            datetime(2026, 12, 6, 20, 0, tzinfo=self.now.tzinfo),
            datetime.fromisoformat(tomorrow["due_at"]).astimezone(self.now.tzinfo),
        )
        self.assertEqual(
            datetime(2026, 12, 5, 20, 0, tzinfo=self.now.tzinfo),
            datetime.fromisoformat(today["due_at"]).astimezone(self.now.tzinfo),
        )

    def test_tomorrow_without_time_uses_local_morning_default(self):
        parsed = parse_simple_reminder("amanhã pagar conta", now=self.now)
        self.assertEqual("pagar conta", parsed["title"])
        self.assertEqual("2026-12-06T09:00", parsed["due_at"][:16])

    def test_persisted_timezone_aware_reminder_is_normalized_before_due_check(self):
        agenda.AGENDA_FILE.write_text(
            json.dumps([{
                "id": "remote-id",
                "uuid": "remote-id",
                "legacy_id": None,
                "title": "remote",
                "due_at": "2026-12-05T20:00:00+00:00",
                "recurrence": "once",
                "status": "pending",
                "notified_at": None,
            }]),
            encoding="utf-8",
        )

        due = agenda.due_reminders(now=datetime(2030, 1, 1))

        self.assertEqual(["remote-id"], [item["id"] for item in due])
        saved = json.loads(agenda.AGENDA_FILE.read_text(encoding="utf-8"))
        self.assertNotIn("+00:00", saved[0]["due_at"])

    def test_invalid_or_incomplete_simple_expression_is_not_claimed(self):
        self.assertIsNone(parse_simple_reminder("daqui a 0 minutos"))
        self.assertIsNone(
            parse_simple_reminder("hoje às 25:99 revisar relatório", now=self.now)
        )
        self.assertIsNone(parse_simple_reminder("amanhã", now=self.now))


if __name__ == "__main__":
    unittest.main()
