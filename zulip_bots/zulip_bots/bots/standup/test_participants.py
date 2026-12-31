"""
Tests for standup participant management. The bot uses top-level imports, so run with:
  PYTHONPATH=zulip_bots/zulip_bots/bots/standup:zulip_bots/zulip_bots:zulip \
    python -m unittest zulip_bots/zulip_bots/bots/standup/test_participants.py
"""

import os
import tempfile
import unittest
from unittest.mock import MagicMock, patch

import database
import standup

STREAM = "456"


def user(uid, name, **extra):
    return {"user_id": uid, "full_name": name, "email": f"u{uid}@example.com",
            "is_bot": False, "is_active": True, **extra}


class ParticipantTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        env = patch.dict(os.environ, {"SQLITE_DB_PATH": os.path.join(tmp.name, "t.db"), "DATABASE_URL": ""})
        env.start()
        self.addCleanup(env.stop)
        database.init_db()
        database.get_or_create_channel(STREAM, "team", {})
        database.update_channel(STREAM, {"days": "all", "skip_holidays": False})

        self.members = [user(1, "Ann"), user(2, "Bob"), user(3, "Cy Lee"),
                        user(4, "Sam"), user(5, "Sam"), user(6, "Robo", is_bot=True)]
        self.subscribers = {"result": "success", "subscribers": [1, 2, 3, 4, 5, 6]}
        self.client = MagicMock()
        self.client.get_users.side_effect = lambda: {"result": "success", "members": self.members}
        self.client.call_endpoint.side_effect = lambda **kw: self.subscribers
        self.client.get_subscribers.side_effect = lambda **kw: self.subscribers
        self.client.send_message.return_value = {"result": "success"}
        self.bot = standup.StandupHandler()
        self.bot.bot_handler = MagicMock(_client=self.client)
        self.bot.scheduler = MagicMock()
        self.bot._send_private_message = MagicMock()
        self.bot._send_stream_message = MagicMock()
        database.add_channel_participants(STREAM, ["1", "2", "3"])

    def run_command(self, content):
        self.bot.bot_handler.send_reply.reset_mock()
        self.bot.handle_message({"type": "stream", "content": content, "sender_id": 1,
                                 "sender_email": "u1@example.com", "display_recipient": "team",
                                 "stream_id": int(STREAM)}, self.bot.bot_handler)
        self.bot.bot_handler.send_reply.assert_called_once()
        return self.bot.bot_handler.send_reply.call_args[0][1]

    def participants(self):
        return sorted(database.get_channel_participants(STREAM))

    def prompted(self):
        return sorted(c[0][1] for c in self.bot._send_private_message.call_args_list)

    def test_prompt_prunes_deactivated_and_unsubscribed(self):
        self.members[1]["is_active"] = False
        self.subscribers["subscribers"] = [1, 2]
        self.bot._send_standup_prompts(STREAM)
        self.assertEqual(self.participants(), ["1"])
        self.assertEqual(self.prompted(), ["u1@example.com"])

    def test_subscriber_failure_only_prunes_deactivated(self):
        self.members[1]["is_active"] = False
        for response in ({"result": "error", "msg": "x"}, {"result": "success", "subscribers": []}):
            self.subscribers = response
            self.bot._send_standup_prompts(STREAM)
            self.assertEqual(self.participants(), ["1", "3"])

    def test_user_list_failure_prunes_nobody(self):
        self.client.get_users.side_effect = lambda: {"result": "error", "msg": "x"}
        self.bot._send_standup_prompts(STREAM)
        self.assertEqual(self.participants(), ["1", "2", "3"])

    def test_remove_survives_setup_and_add_undoes_it(self):
        self.assertIn("Removed", self.run_command("/standup remove @**Cy Lee**"))
        self.assertEqual(self.participants(), ["1", "2"])
        self.run_command("/standup setup")
        self.assertEqual(self.participants(), ["1", "2", "4", "5"])
        self.run_command("/standup add @**Cy Lee|3**")
        self.run_command("/standup setup")
        self.assertEqual(self.participants(), ["1", "2", "3", "4", "5"])

    def test_remove_after_prompt_stops_reminder_and_pending(self):
        self.bot._send_standup_prompts(STREAM)
        today = self.bot._channel_today(database.get_channel(STREAM)).isoformat()
        database.create_or_update_standup_response("2", STREAM, today, "partial")
        self.run_command("/standup remove @**Bob** u3@example.com")
        self.assertEqual(database.get_standup_prompt(STREAM, today)["pending_responses"], ["1"])
        self.bot._send_private_message.reset_mock()
        self.bot._send_standup_reminders(STREAM)
        self.assertEqual(self.prompted(), ["u1@example.com"])
        with patch.object(standup.ai_summary.summary_generator, "is_available", return_value=False):
            self.bot._generate_and_post_summary(STREAM)
        summary = self.bot._send_stream_message.call_args[0][3]
        self.assertIn("**1/2 responded** · No update from: Ann\n", summary)

    def test_ambiguous_unknown_and_missing_names(self):
        self.assertIn("several people", self.run_command("/standup remove @**Sam**"))
        self.assertIn("not found", self.run_command("/standup remove @**Nobody**"))
        self.assertIn("Say who", self.run_command("/standup remove"))
        self.assertEqual(self.participants(), ["1", "2", "3"])

    def test_add_rejects_bots_and_non_subscribers(self):
        self.subscribers["subscribers"] = [1, 2, 3, 6]
        self.assertIn("is a bot", self.run_command("/standup add @**Robo**"))
        self.assertIn("not subscribed", self.run_command("/standup add @**Sam|4**"))
        self.assertEqual(self.participants(), ["1", "2", "3"])

    def scheduled(self):
        """Map each scheduled job to its trigger."""
        return {c[1]["id"]: str(c[0][1]) + str(c[0][1].timezone)
                for c in self.bot.scheduler.add_job.call_args_list}

    def test_resume_schedules_jobs(self):
        self.run_command("/standup pause")
        self.bot.scheduler.add_job.reset_mock()
        self.assertIn("resumed", self.run_command("/standup resume"))
        self.assertEqual(sorted(self.scheduled()), [f"{j}_{STREAM}" for j in ("prompt", "reminder", "summary")])

    def test_setup_again_keeps_saved_settings(self):
        saved = {"prompt_time": "08:00", "reminder_time": "10:00", "cutoff_time": "11:00",
                 "timezone": "America/New_York", "days": "mon,wed", "holiday_country": "US",
                 "skip_holidays": False, "is_active": False}
        database.update_channel(STREAM, saved)
        reply = self.run_command("/standup setup")
        self.assertIn("Holiday skipping is off", reply)
        channel = database.get_channel(STREAM)
        self.assertEqual({k: channel[k] for k in saved}, {**saved, "is_active": True})
        job = self.scheduled()[f"prompt_{STREAM}"]
        for part in ("day_of_week='0,2'", "hour='8'", "America/New_York"):
            self.assertIn(part, job)

    def test_setup_again_saves_given_times(self):
        self.run_command("/standup setup 07:15")
        channel = database.get_channel(STREAM)
        self.assertEqual((channel["prompt_time"], channel["reminder_time"]), ("07:15", "11:45"))
        self.assertIn("minute='15'", self.scheduled()[f"prompt_{STREAM}"])

    def test_first_setup_uses_defaults(self):
        with database.get_db_connection() as conn:
            conn.execute("DELETE FROM channels")
            conn.commit()
        self.assertIn("Weekdays", self.run_command("/standup setup"))
        channel = database.get_channel(STREAM)
        self.assertEqual((channel["prompt_time"], channel["timezone"], channel["days"]),
                         ("09:30", "Africa/Lagos", "mon,tue,wed,thu,fri"))


if __name__ == "__main__":
    unittest.main()
