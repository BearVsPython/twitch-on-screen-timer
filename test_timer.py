import json
import tempfile
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from timer import SubathonTimer, subscription_time_seconds


class SubathonTimerTests(unittest.TestCase):
    def test_subscription_tiers_and_gift_count_set_added_seconds(self) -> None:
        self.assertEqual(subscription_time_seconds("1000"), 45 * 60)
        self.assertEqual(subscription_time_seconds("2000"), 2 * 45 * 60)
        self.assertEqual(subscription_time_seconds("3000"), 3 * 45 * 60)
        self.assertEqual(subscription_time_seconds("2000", count=4), 8 * 45 * 60)

        with self.assertRaisesRegex(ValueError, "Unsupported subscription tier"):
            subscription_time_seconds("4000")

    def test_new_timer_starts_at_six_hours_and_adds_time(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            timer = SubathonTimer(Path(directory) / "state.json")

            self.assertGreaterEqual(timer.remaining_seconds, 6 * 60 * 60 - 1)
            self.assertLessEqual(timer.remaining_seconds, 6 * 60 * 60)
            timer.add_seconds(75)
            self.assertGreaterEqual(timer.remaining_seconds, 6 * 60 * 60 + 74)
            self.assertLessEqual(timer.remaining_seconds, 6 * 60 * 60 + 75)
            timer.save()

            state = json.loads((Path(directory) / "state.json").read_text(encoding="utf-8"))
            self.assertIn("remaining_seconds", state)
            self.assertNotIn("deadline", state)

            restored_timer = SubathonTimer(Path(directory) / "state.json")
            self.assertGreaterEqual(restored_timer.remaining_seconds, 6 * 60 * 60 + 74)
            self.assertLessEqual(restored_timer.remaining_seconds, 6 * 60 * 60 + 75)

    def test_saved_remaining_time_pauses_while_program_is_off(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            state_path = Path(directory) / "state.json"
            state_path.write_text(json.dumps({"remaining_seconds": 2700}), encoding="utf-8")

            timer = SubathonTimer(state_path)
            self.assertEqual(timer.remaining_seconds, 2700)

            time.sleep(1.1)
            restored_timer = SubathonTimer(state_path)
            self.assertEqual(restored_timer.remaining_seconds, 2700)

    def test_follow_reward_is_only_claimed_once_and_persists(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            state_path = Path(directory) / "state.json"
            timer = SubathonTimer(state_path)

            self.assertTrue(timer.claim_follow_reward("user-123"))
            self.assertFalse(timer.claim_follow_reward("user-123"))
            timer.add_seconds(5 * 60)
            timer.save()

            restored_timer = SubathonTimer(state_path)
            self.assertFalse(restored_timer.claim_follow_reward("user-123"))
            self.assertGreaterEqual(restored_timer.remaining_seconds, 5 * 60 - 1)

    def test_legacy_deadline_state_is_migrated_to_remaining_seconds(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            state_path = Path(directory) / "state.json"
            deadline = datetime.now(timezone.utc) + timedelta(minutes=45)
            state_path.write_text(json.dumps({"deadline": deadline.isoformat()}), encoding="utf-8")

            timer = SubathonTimer(state_path)

            state = json.loads(state_path.read_text(encoding="utf-8"))
            self.assertIn("remaining_seconds", state)
            self.assertNotIn("deadline", state)
            self.assertGreater(timer.remaining_seconds, 44 * 60)

    def test_invalid_state_is_reported(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            state_path = Path(directory) / "state.json"
            state_path.write_text("invalid", encoding="utf-8")

            with self.assertRaisesRegex(ValueError, "Unable to load timer state"):
                SubathonTimer(state_path)


if __name__ == "__main__":
    unittest.main()
