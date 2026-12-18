"""Unit tests for attendance_bot.py using only the Python standard library."""

import copy
import datetime as dt
import io
import json
import os
import random
import tempfile
import unittest
from contextlib import redirect_stdout
from unittest import mock

import attendance_bot as bot


def make_config(dry_run=False, force=False, morning_check=False):
    return bot.Config(
        bot_token="123:test-token",
        chat_id=-100999,
        ilham_id=101,
        nia_id=202,
        nia_id_2=203,
        gh_token="ghp_test",
        repo="owner/hadirIn",
        dry_run=dry_run,
        force=force,
        morning_check=morning_check,
    )


def wib(year, month, day, hour, minute, second=0):
    return dt.datetime(year, month, day, hour, minute, second, tzinfo=bot.WIB)


class FakeBackend:
    """In-memory stub for GitHub state and Telegram Bot API calls."""

    def __init__(self, initial_state=None, update_pages=None):
        self.state = copy.deepcopy(initial_state)
        self.sha = "sha-initial" if initial_state is not None else None
        self.update_pages = list(update_pages or [])
        self.sent_messages = []
        self.get_update_calls = []
        self.state_writes = []

    def read_state(self, _config):
        if self.state is None:
            return {
                "date": "",
                "offset": 0,
                "replied": [],
                "last_sent": 0,
                "last_slot": -1,
                "reminded": False,
                "last_followup": None,
                "thanked": False,
            }, None
        return copy.deepcopy(self.state), self.sha

    def write_state(self, _config, state, _sha):
        self.state = copy.deepcopy(state)
        self.state_writes.append(copy.deepcopy(state))

    def telegram(self, _config, method, params=None):
        params = dict(params or {})
        if method == "getUpdates":
            self.get_update_calls.append(params)
            if not self.update_pages:
                return {"ok": True, "result": []}
            if "offset" not in params:
                # Dry-run reads without offset; return the first page non-destructively.
                return {"ok": True, "result": list(self.update_pages[0])}
            offset = params["offset"]
            batch = []
            for page in self.update_pages:
                matching = [item for item in page if item["update_id"] >= offset]
                if matching:
                    batch = matching
                    break
            return {"ok": True, "result": batch}
        if method == "sendMessage":
            self.sent_messages.append(params["text"])
            return {"ok": True, "result": {"message_id": len(self.sent_messages)}}
        raise AssertionError(f"Unexpected Telegram method: {method}")


class AttendanceBotTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.holiday_path = os.path.join(self.temp_dir.name, "holidays.json")
        self.nia_off_path = os.path.join(self.temp_dir.name, "nia_off.json")
        with open(self.holiday_path, "w", encoding="utf-8") as handle:
            json.dump(
                {"2026-12-25": {"type": "national", "name": "Hari Raya Natal"}},
                handle,
            )
        with open(self.nia_off_path, "w", encoding="utf-8") as handle:
            json.dump(
                {
                    "ranges": [
                        {
                            "start": "2026-12-21",
                            "end": "2026-12-23",
                            "name": "Libur Semester Ganjil",
                        }
                    ]
                },
                handle,
            )

    def tearDown(self):
        self.temp_dir.cleanup()

    def _run_with_backend(self, backend, config, now, rng=None):
        output = io.StringIO()
        with (
            mock.patch.object(bot, "read_state", side_effect=backend.read_state),
            mock.patch.object(bot, "write_state", side_effect=backend.write_state),
            mock.patch.object(bot, "telegram", side_effect=backend.telegram),
            redirect_stdout(output),
        ):
            bot.run(
                config,
                now=now,
                holiday_path=self.holiday_path,
                nia_off_path=self.nia_off_path,
                rng=rng,
            )
        return output.getvalue()

    def test_national_holiday_skips_evening_before_reading_state_or_telegram(self):
        config = make_config()
        with (
            mock.patch.object(bot, "read_state", side_effect=AssertionError("should not read state")),
            mock.patch.object(bot, "telegram", side_effect=AssertionError("should not call telegram")),
            redirect_stdout(io.StringIO()) as out,
        ):
            bot.run(
                config,
                now=wib(2026, 12, 25, 16, 30),
                holiday_path=self.holiday_path,
                nia_off_path=self.nia_off_path,
            )
        self.assertIn("Hari Raya Natal", out.getvalue())

        # At 08:00 on a national holiday (Fri 2026-12-25), Ilham is still checked
        # against Thu 2026-12-24, while Nia is skipped until Mon 2026-12-28.
        backend = FakeBackend(
            initial_state={
                "date": "2026-12-24",
                "offset": 10,
                "replied": [],
                "last_sent": 1000,
                "last_slot": 999000,
                "reminded": True,
                "thanked": False,
            }
        )
        self._run_with_backend(backend, config, wib(2026, 12, 25, 8, 0))
        self.assertEqual(len(backend.sent_messages), 1)
        self.assertIn("Ilham", backend.sent_messages[0])
        self.assertIn("Kamis, 24 Desember 2026", backend.sent_messages[0])

        # Mon 2026-12-28 08:00: Nia gets notified for Thu 2026-12-24; Ilham is not re-notified.
        self._run_with_backend(backend, config, wib(2026, 12, 28, 8, 0))
        self.assertEqual(len(backend.sent_messages), 2)
        self.assertIn("Nia", backend.sent_messages[1])
        self.assertIn("Kamis, 24 Desember 2026", backend.sent_messages[1])

    def test_pre_window_run_does_not_skip_first_reminder_at_1630(self):
        backend = FakeBackend(
            initial_state={
                "date": "2026-12-07",
                "offset": 10,
                "replied": ["Ilham", "Nia"],
                "last_sent": 1000,
                "last_slot": 998100,
                "reminded": True,
                "thanked": True,
            }
        )
        config = make_config()
        # Manual run before 16:28 WIB resets date to today, without marking reminded=True.
        self._run_with_backend(backend, config, wib(2026, 12, 8, 10, 0))
        self.assertEqual(backend.sent_messages, [])
        self.assertFalse(backend.state["reminded"])

        # At 16:30 WIB, the first reminder must still come from FIRST_REMINDERS.
        self._run_with_backend(backend, config, wib(2026, 12, 8, 16, 30))
        self.assertEqual(len(backend.sent_messages), 1)
        expected_first = bot.daily_pick(bot.FIRST_REMINDERS, "2026-12-08", "first").format(
            who="Ilham, Nia"
        )
        self.assertEqual(backend.sent_messages[0], expected_first)
        self.assertTrue(backend.state["reminded"])

    def test_followup_reminders_are_randomized_and_never_repeat_back_to_back(self):
        backend = FakeBackend(
            initial_state={
                "date": "2026-12-08",
                "offset": 10,
                "replied": [],
                "last_sent": 1000,
                "last_slot": 998177,
                "reminded": True,
                "last_followup": None,
                "thanked": False,
            }
        )
        config = make_config()
        rng = random.Random(42)

        self._run_with_backend(backend, config, wib(2026, 12, 8, 17, 0), rng=rng)
        self._run_with_backend(backend, config, wib(2026, 12, 8, 17, 30), rng=rng)
        self._run_with_backend(backend, config, wib(2026, 12, 8, 18, 0), rng=rng)

        self.assertEqual(len(backend.sent_messages), 3)
        self.assertNotEqual(backend.sent_messages[0], backend.sent_messages[1])
        self.assertNotEqual(backend.sent_messages[1], backend.sent_messages[2])

    def test_early_cron_jitter_and_2100_final_slot_cap(self):
        backend = FakeBackend()
        config = make_config()

        # 2 seconds before 16:30 still triggers the 16:30 first reminder.
        self._run_with_backend(backend, config, wib(2026, 12, 8, 16, 29, 58))
        self.assertEqual(len(backend.sent_messages), 1)

        # 5 seconds before 17:00 advances to the 17:00 slot and sends follow-up.
        self._run_with_backend(backend, config, wib(2026, 12, 8, 16, 59, 55))
        self.assertEqual(len(backend.sent_messages), 2)

        # Duplicate trigger inside the 17:00 slot does not resend.
        self._run_with_backend(backend, config, wib(2026, 12, 8, 17, 0, 20))
        self.assertEqual(len(backend.sent_messages), 2)

        # Delayed 21:00 run at 21:25 still sends the 21:00 reminder.
        self._run_with_backend(backend, config, wib(2026, 12, 8, 21, 25, 0))
        self.assertEqual(len(backend.sent_messages), 3)

        # Late run at 21:29 after 21:00 already sent must NOT send a 21:30 reminder.
        self._run_with_backend(backend, config, wib(2026, 12, 8, 21, 29, 0))
        self.assertEqual(len(backend.sent_messages), 3)

    def test_no_empty_state_writes_when_nothing_changes(self):
        now = wib(2026, 12, 8, 18, 30)
        slot = int((now.timestamp() + bot.SLOT_TOLERANCE_SECONDS) // bot.SLOT_SECONDS)
        backend = FakeBackend(
            initial_state={
                "date": "2026-12-08",
                "offset": 55,
                "replied": ["Ilham", "Nia"],
                "last_sent": now.timestamp() - 1800,
                "last_slot": slot - 1,
                "reminded": True,
                "last_followup": 3,
                "thanked": True,
            }
        )
        config = make_config()
        self._run_with_backend(backend, config, wib(2026, 12, 8, 19, 0))
        self.assertEqual(backend.sent_messages, [])
        self.assertEqual(backend.state_writes, [])

    def test_pagination_reads_over_100_updates_and_matches_nia_second_account(self):
        reply_ts = int(wib(2026, 12, 8, 16, 10).timestamp())
        page1 = [
            {
                "update_id": i,
                "message": {
                    "chat": {"id": -100999},
                    "from": {"id": 999999, "is_bot": False},
                    "date": reply_ts,
                    "text": "noise",
                },
            }
            for i in range(1, 101)
        ]
        page2 = [
            {
                "update_id": 101,
                "message": {
                    "chat": {"id": -100999},
                    "from": {"id": 101, "is_bot": False},
                    "date": reply_ts,
                    "text": "done",
                },
            },
            {
                "update_id": 102,
                "message": {
                    "chat": {"id": -100999},
                    "from": {"id": 203, "is_bot": False},  # NIA_ID_2
                    "date": reply_ts,
                    "text": "sudah",
                },
            },
        ]
        backend = FakeBackend(update_pages=[page1, page2])
        config = make_config()

        self._run_with_backend(backend, config, wib(2026, 12, 8, 16, 30))
        self.assertEqual(len(backend.get_update_calls), 2)
        self.assertEqual(backend.state["offset"], 103)
        self.assertEqual(backend.state["replied"], ["Ilham", "Nia"])
        self.assertTrue(backend.state["thanked"])
        self.assertEqual(len(backend.sent_messages), 1)
        self.assertIn("Ilham", backend.sent_messages[0])
        self.assertIn("Nia", backend.sent_messages[0])

    def test_nia_off_expects_only_ilham_and_uses_solo_thanks(self):
        reply_ts = int(wib(2026, 12, 21, 16, 35).timestamp())
        backend = FakeBackend(
            update_pages=[
                [
                    {
                        "update_id": 10,
                        "message": {
                            "chat": {"id": -100999},
                            "from": {"id": 101, "is_bot": False},
                            "date": reply_ts,
                            "text": "checked in",
                        },
                    }
                ]
            ]
        )
        config = make_config()
        self._run_with_backend(backend, config, wib(2026, 12, 21, 17, 0))
        self.assertEqual(len(backend.sent_messages), 1)
        expected = bot.daily_pick(
            bot.THANK_YOU_SOLO_MESSAGES, "2026-12-21", "thanks_solo"
        )
        self.assertEqual(backend.sent_messages[0], expected)

    def test_off_and_status_commands(self):
        morning_ts = int(wib(2026, 12, 8, 8, 30).timestamp())
        afternoon_ts = int(wib(2026, 12, 8, 16, 35).timestamp())
        backend = FakeBackend(
            update_pages=[
                [
                    {
                        "update_id": 1,
                        "message": {
                            "chat": {"id": -100999},
                            "from": {"id": 101, "is_bot": False},
                            "date": morning_ts,
                            "text": "/off nia",
                        },
                    },
                    {
                        "update_id": 2,
                        "message": {
                            "chat": {"id": -100999},
                            "from": {"id": 101, "is_bot": False},
                            "date": afternoon_ts,
                            "text": "/status",
                        },
                    },
                ]
            ]
        )
        config = make_config()
        self._run_with_backend(backend, config, wib(2026, 12, 8, 16, 36))

        # /status should NOT mark Ilham as replied; /off nia excused Nia.
        self.assertEqual(backend.state["replied"], ["Nia"])
        self.assertEqual(len(backend.sent_messages), 2)
        self.assertIn("Pending: Ilham", backend.sent_messages[0])
        self.assertIn("Ilham", backend.sent_messages[1])
        self.assertNotIn("Nia", backend.sent_messages[1])

    def test_dry_run_reads_without_offset_and_does_not_write_or_send(self):
        backend = FakeBackend(
            initial_state={
                "date": "2026-12-08",
                "offset": 50,
                "replied": [],
                "last_sent": 0,
                "last_slot": -1,
                "reminded": False,
                "last_followup": None,
                "thanked": False,
            },
            update_pages=[[]],
        )
        config = make_config(dry_run=True)
        out = self._run_with_backend(backend, config, wib(2026, 12, 8, 16, 30))

        self.assertEqual(backend.get_update_calls, [{"limit": 100}])
        self.assertEqual(backend.sent_messages, [])
        self.assertEqual(backend.state_writes, [])
        self.assertIn("actions: first_reminder", out)
        self.assertIn("dry_run: True", out)

    def test_fail_open_and_expiry_warnings_for_calendars(self):
        with redirect_stdout(io.StringIO()) as out:
            holidays = bot.load_holidays(
                today=dt.date(2029, 1, 5), path=self.holiday_path
            )
            ranges = bot.load_nia_off(
                today=dt.date(2029, 1, 5), path=self.nia_off_path
            )
        self.assertIn("2026-12-25", holidays)
        self.assertEqual(len(ranges), 1)
        self.assertIn("no entries for 2029", out.getvalue())
        self.assertIn("before 2029-01-05", out.getvalue())

        with redirect_stdout(io.StringIO()) as err_out:
            missing_h = bot.load_holidays(path=os.path.join(self.temp_dir.name, "missing.json"))
            missing_n = bot.load_nia_off(path=os.path.join(self.temp_dir.name, "missing2.json"))
        self.assertEqual(missing_h, {})
        self.assertEqual(missing_n, [])
        self.assertIn("WARNING:", err_out.getvalue())

    def test_load_dotenv_does_not_override_existing_env(self):
        env_path = os.path.join(self.temp_dir.name, ".env")
        with open(env_path, "w", encoding="utf-8") as handle:
            handle.write("TEST_BOT_VAR='from_file'\nTEST_EXISTING='ignored'\n")
        with mock.patch.dict(os.environ, {"TEST_EXISTING": "from_env"}, clear=False):
            bot.load_dotenv(env_path)
            self.assertEqual(os.environ["TEST_BOT_VAR"], "from_file")
            self.assertEqual(os.environ["TEST_EXISTING"], "from_env")
            os.environ.pop("TEST_BOT_VAR", None)

    def test_backwards_compatible_state_without_reminded_key(self):
        now = wib(2026, 12, 8, 17, 30)
        prev_slot = int((now.timestamp() + bot.SLOT_TOLERANCE_SECONDS) // bot.SLOT_SECONDS) - 1
        backend = FakeBackend(
            initial_state={
                "date": "2026-12-08",
                "offset": 50,
                "replied": [],
                "last_sent": now.timestamp() - 1800,
                "last_slot": prev_slot,
                "thanked": False,
            }
        )
        config = make_config()
        self._run_with_backend(backend, config, now, rng=random.Random(1))
        self.assertEqual(len(backend.sent_messages), 1)
        self.assertIn(
            backend.sent_messages[0],
            [item.format(who="Ilham, Nia") for item in bot.FOLLOWUP_REMINDERS],
        )

    def test_telegram_retries_transient_http_and_redacts_token_on_failure(self):
        config = make_config()

        class FakeResponse:
            def __init__(self, payload):
                self._payload = payload

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def read(self):
                return json.dumps(self._payload).encode()

        err_502 = bot.urllib.error.HTTPError(
            "https://api.telegram.org/bot123:test-token/getUpdates",
            502,
            "Bad Gateway",
            {},
            io.BytesIO(b"bad gateway"),
        )
        with (
            mock.patch.object(
                bot.urllib.request,
                "urlopen",
                side_effect=[err_502, FakeResponse({"ok": True, "result": []})],
            ),
            mock.patch.object(bot.time, "sleep") as sleep_mock,
        ):
            res = bot.telegram(config, "getUpdates")
        self.assertTrue(res["ok"])
        sleep_mock.assert_called_once()

        err_401 = bot.urllib.error.HTTPError(
            "https://api.telegram.org/bot123:test-token/getUpdates",
            401,
            "Unauthorized",
            {},
            io.BytesIO(b"Unauthorized"),
        )
        with mock.patch.object(bot.urllib.request, "urlopen", side_effect=err_401):
            with self.assertRaises(RuntimeError) as ctx:
                bot.telegram(config, "getUpdates")
        self.assertNotIn("123:test-token", str(ctx.exception))
        self.assertIsNone(ctx.exception.__cause__)

    def test_morning_check_notifies_only_absent_person_and_does_not_block_1630(self):
        # 2026-12-17 (Thursday) -> Ilham absent, Nia present.
        backend = FakeBackend(
            initial_state={
                "date": "2026-12-17",
                "offset": 10,
                "replied": ["Nia"],
                "last_sent": 1000,
                "last_slot": 999000,
                "reminded": True,
                "thanked": False,
            }
        )
        config = make_config()

        # 2026-12-18 (Friday) 08:00 WIB -> notify only Ilham in Indonesian.
        self._run_with_backend(backend, config, wib(2026, 12, 18, 8, 0))
        self.assertEqual(len(backend.sent_messages), 1)
        self.assertIn("Ilham", backend.sent_messages[0])
        self.assertNotIn("Nia", backend.sent_messages[0])
        self.assertIn("Kamis, 17 Desember 2026", backend.sent_messages[0])
        self.assertTrue(backend.state["morning_checked"])
        self.assertFalse(backend.state["reminded"])

        # Duplicate trigger at 08:15 WIB must not resend.
        self._run_with_backend(backend, config, wib(2026, 12, 18, 8, 15))
        self.assertEqual(len(backend.sent_messages), 1)

        # At 16:30 WIB, first evening reminder must still come from FIRST_REMINDERS.
        self._run_with_backend(backend, config, wib(2026, 12, 18, 16, 30))
        self.assertEqual(len(backend.sent_messages), 2)
        expected_first = bot.daily_pick(bot.FIRST_REMINDERS, "2026-12-18", "first").format(
            who="Ilham, Nia"
        )
        self.assertEqual(backend.sent_messages[1], expected_first)

    def test_morning_check_sends_separate_messages_when_both_missed(self):
        backend = FakeBackend(
            initial_state={
                "date": "2026-12-17",
                "offset": 10,
                "replied": [],
                "last_sent": 1000,
                "last_slot": 999000,
                "reminded": True,
                "thanked": False,
            }
        )
        config = make_config()
        self._run_with_backend(backend, config, wib(2026, 12, 18, 8, 0))
        self.assertEqual(len(backend.sent_messages), 2)
        self.assertIn("Ilham", backend.sent_messages[0])
        self.assertNotIn("Nia", backend.sent_messages[0])
        self.assertIn("Nia", backend.sent_messages[1])
        self.assertNotIn("Ilham", backend.sent_messages[1])

    def test_morning_check_skips_nia_during_nia_off_and_checks_after_break(self):
        # setUp has nia_off 2026-12-21 (Mon) .. 2026-12-23 (Wed).
        # Fri 2026-12-18 had no replies.
        backend = FakeBackend(
            initial_state={
                "date": "2026-12-18",
                "offset": 10,
                "replied": [],
                "last_sent": 1000,
                "last_slot": 999000,
                "reminded": True,
                "thanked": False,
            }
        )
        config = make_config()

        # Sat 2026-12-19 08:00: Ilham is notified for Fri 2026-12-18; Nia is skipped.
        self._run_with_backend(backend, config, wib(2026, 12, 19, 8, 0))
        self.assertEqual(len(backend.sent_messages), 1)
        self.assertIn("Ilham", backend.sent_messages[0])
        self.assertIn("Jumat, 18 Desember 2026", backend.sent_messages[0])

        # Mon 2026-12-21 08:00 (Nia off): Ilham already notified on Sat, Nia is off -> nothing sent.
        self._run_with_backend(backend, config, wib(2026, 12, 21, 8, 0))
        self.assertEqual(len(backend.sent_messages), 1)

        # Simulate Tue 22 & Wed 23 where Ilham replied.
        backend.state["history"]["2026-12-21"] = {"replied": ["Ilham"]}
        backend.state["history"]["2026-12-22"] = {"replied": ["Ilham"]}
        backend.state["date"] = "2026-12-23"
        backend.state["replied"] = ["Ilham"]

        # Thu 2026-12-24 08:00 (first Nia workday after break):
        # Ilham attended 2026-12-23; Nia's last workday was 2026-12-18 and she missed it.
        self._run_with_backend(backend, config, wib(2026, 12, 24, 8, 0))
        self.assertEqual(len(backend.sent_messages), 2)
        self.assertIn("Nia", backend.sent_messages[1])
        self.assertIn("Jumat, 18 Desember 2026", backend.sent_messages[1])

    def test_morning_check_late_reply_until_midnight_counts_for_yesterday(self):
        late_reply_ts = int(wib(2026, 12, 17, 22, 45).timestamp())
        morning_chat_ts = int(wib(2026, 12, 18, 7, 30).timestamp())
        backend = FakeBackend(
            initial_state={
                "date": "2026-12-17",
                "offset": 1,
                "replied": [],
                "last_sent": 1000,
                "last_slot": 999000,
                "reminded": True,
                "thanked": False,
            },
            update_pages=[
                [
                    {
                        "update_id": 1,
                        "message": {
                            "chat": {"id": -100999},
                            "from": {"id": 101, "is_bot": False},
                            "date": late_reply_ts,
                            "text": "baru sempat absen",
                        },
                    },
                    {
                        "update_id": 2,
                        "message": {
                            "chat": {"id": -100999},
                            "from": {"id": 202, "is_bot": False},
                            "date": morning_chat_ts,
                            "text": "selamat pagi",
                        },
                    },
                ]
            ],
        )
        config = make_config()
        self._run_with_backend(backend, config, wib(2026, 12, 18, 8, 0))

        # Ilham's 22:45 reply counts for 2026-12-17; Nia's 07:30 chat does NOT.
        self.assertEqual(backend.state["history"]["2026-12-17"]["replied"], ["Ilham"])
        self.assertEqual(backend.state["replied"], [])
        self.assertEqual(len(backend.sent_messages), 1)
        self.assertIn("Nia", backend.sent_messages[0])
        self.assertNotIn("Ilham", backend.sent_messages[0])

    def test_friday_missed_notifies_ilham_on_saturday_and_nia_on_monday(self):
        # Fri 2026-12-18 (normal weekday) -> neither replied.
        backend = FakeBackend(
            initial_state={
                "date": "2026-12-18",
                "offset": 10,
                "replied": [],
                "last_sent": 1000,
                "last_slot": 999000,
                "reminded": True,
                "thanked": False,
            }
        )
        config = make_config()

        # Sat 2026-12-19 08:00: Ilham is reminded for Fri 2026-12-18; Nia is NOT.
        self._run_with_backend(backend, config, wib(2026, 12, 19, 8, 0))
        self.assertEqual(len(backend.sent_messages), 1)
        self.assertIn("Ilham", backend.sent_messages[0])
        self.assertIn("Jumat, 18 Desember 2026", backend.sent_messages[0])

        # Sat 2026-12-19 16:30: weekend evening skips before reading state/Telegram.
        with (
            mock.patch.object(bot, "read_state", side_effect=AssertionError("should not read state")),
            mock.patch.object(bot, "telegram", side_effect=AssertionError("should not call telegram")),
            redirect_stdout(io.StringIO()) as out,
        ):
            bot.run(
                config,
                now=wib(2026, 12, 19, 16, 30),
                holiday_path=self.holiday_path,
                nia_off_path=self.nia_off_path,
            )
        self.assertIn("weekend", out.getvalue())

        # Sun 2026-12-20 08:00: Ilham must NOT be re-notified; Nia still skipped.
        self._run_with_backend(backend, config, wib(2026, 12, 20, 8, 0))
        self.assertEqual(len(backend.sent_messages), 1)

        # Mon 2026-12-21 08:00 on a normal Monday (without nia_off):
        # Nia is notified for Fri 2026-12-18; Ilham is NOT re-notified.
        normal_nia_off_path = os.path.join(self.temp_dir.name, "no_nia_off.json")
        with open(normal_nia_off_path, "w", encoding="utf-8") as handle:
            json.dump({"ranges": []}, handle)
        with (
            mock.patch.object(bot, "read_state", side_effect=backend.read_state),
            mock.patch.object(bot, "write_state", side_effect=backend.write_state),
            mock.patch.object(bot, "telegram", side_effect=backend.telegram),
            redirect_stdout(io.StringIO()),
        ):
            bot.run(
                config,
                now=wib(2026, 12, 21, 8, 0),
                holiday_path=self.holiday_path,
                nia_off_path=normal_nia_off_path,
            )
        self.assertEqual(len(backend.sent_messages), 2)
        self.assertIn("Nia", backend.sent_messages[1])
        self.assertIn("Jumat, 18 Desember 2026", backend.sent_messages[1])

    def test_morning_check_skips_missing_history(self):
        # 2026-12-25 (Fri) is national holiday in setUp.
        # On Mon 2026-12-28 08:00, missing 2026-12-24 in history -> no alarm.
        backend = FakeBackend(
            initial_state={
                "date": "2026-12-23",
                "offset": 10,
                "replied": ["Ilham", "Nia"],
                "last_sent": 1000,
                "last_slot": 999000,
                "reminded": True,
                "thanked": True,
            }
        )
        config = make_config()
        self._run_with_backend(backend, config, wib(2026, 12, 28, 8, 0))
        self.assertEqual(backend.sent_messages, [])

    def test_morning_check_does_not_run_on_force_in_afternoon(self):
        # FORCE=true at 14:00 on a weekday must not trigger the 08:00 missed check.
        backend2 = FakeBackend(
            initial_state={
                "date": "2026-12-17",
                "offset": 10,
                "replied": [],
                "last_sent": 1000,
                "last_slot": 999000,
                "reminded": True,
                "thanked": False,
            }
        )
        self._run_with_backend(backend2, make_config(force=True), wib(2026, 12, 18, 14, 0))
        self.assertEqual(len(backend2.sent_messages), 1)
        self.assertIn(
            backend2.sent_messages[0],
            [item.format(who="Ilham, Nia") for item in bot.FIRST_REMINDERS],
        )

    def test_late_morning_grace_and_manual_morning_check_flag(self):
        # Delayed 08:00 trigger arriving at 09:15 WIB must still run inside 07:58-09:30 WIB.
        backend = FakeBackend(
            initial_state={
                "date": "2026-12-17",
                "offset": 10,
                "replied": ["Nia"],
                "last_sent": 1000,
                "last_slot": 999000,
                "reminded": True,
                "thanked": False,
            }
        )
        self._run_with_backend(backend, make_config(), wib(2026, 12, 18, 9, 15))
        self.assertEqual(len(backend.sent_messages), 1)
        self.assertIn("Ilham", backend.sent_messages[0])
        self.assertTrue(backend.state["morning_checked"])

        # MORNING_CHECK=true at 14:00 runs morning check without triggering evening reminder.
        backend2 = FakeBackend(
            initial_state={
                "date": "2026-12-17",
                "offset": 10,
                "replied": ["Ilham"],
                "last_sent": 1000,
                "last_slot": 999000,
                "reminded": True,
                "thanked": False,
            }
        )
        self._run_with_backend(
            backend2, make_config(morning_check=True), wib(2026, 12, 18, 14, 0)
        )
        self.assertEqual(len(backend2.sent_messages), 1)
        self.assertIn("Nia", backend2.sent_messages[0])
        self.assertFalse(backend2.state["reminded"])

        # Re-running MORNING_CHECK=true without FORCE=true respects deduplication.
        self._run_with_backend(
            backend2, make_config(morning_check=True), wib(2026, 12, 18, 14, 5)
        )
        self.assertEqual(len(backend2.sent_messages), 1)

    def test_partial_send_failure_still_persists_state_for_sent_person(self):
        backend = FakeBackend(
            initial_state={
                "date": "2026-12-17",
                "offset": 10,
                "replied": [],
                "last_sent": 1000,
                "last_slot": 999000,
                "reminded": True,
                "thanked": False,
            }
        )
        original_telegram = backend.telegram
        send_count = 0

        def flaky_telegram(cfg, method, params=None):
            nonlocal send_count
            if method == "sendMessage":
                send_count += 1
                if send_count == 2:
                    raise RuntimeError("Telegram sendMessage failed: 502 Bad Gateway")
            return original_telegram(cfg, method, params)

        with (
            mock.patch.object(bot, "read_state", side_effect=backend.read_state),
            mock.patch.object(bot, "write_state", side_effect=backend.write_state),
            mock.patch.object(bot, "telegram", side_effect=flaky_telegram),
            redirect_stdout(io.StringIO()),
        ):
            with self.assertRaises(RuntimeError):
                bot.run(
                    make_config(),
                    now=wib(2026, 12, 18, 8, 0),
                    holiday_path=self.holiday_path,
                    nia_off_path=self.nia_off_path,
                )

        # Ilham succeeded and was saved; morning_checked remains False so Nia retries next run.
        self.assertEqual(len(backend.sent_messages), 1)
        self.assertIn("Ilham", backend.sent_messages[0])
        self.assertEqual(backend.state["missed_notified"], {"Ilham": "2026-12-17"})
        self.assertFalse(backend.state["morning_checked"])

        # Recovery run sends only Nia and completes morning_checked.
        self._run_with_backend(backend, make_config(), wib(2026, 12, 18, 8, 10))
        self.assertEqual(len(backend.sent_messages), 2)
        self.assertIn("Nia", backend.sent_messages[1])
        self.assertEqual(
            backend.state["missed_notified"],
            {"Ilham": "2026-12-17", "Nia": "2026-12-17"},
        )
        self.assertTrue(backend.state["morning_checked"])


if __name__ == "__main__":
    unittest.main()
