import json
import math
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path


def subscription_time_seconds(tier: str, count: int = 1) -> int:
    tier_multiplier = {"1000": 1, "2000": 2, "3000": 3}.get(tier)
    if tier_multiplier is None:
        raise ValueError(f"Unsupported subscription tier: {tier}")
    if count <= 0:
        raise ValueError("Subscription count must be positive")
    return 45 * 60 * tier_multiplier * count


class SubathonTimer:
    def __init__(self, state_path: Path) -> None:
        self.state_path = state_path
        self.rewarded_followers: set[str] = set()
        if state_path.exists():
            try:
                state = json.loads(state_path.read_text(encoding="utf-8"))
            except (json.JSONDecodeError, OSError) as error:
                raise ValueError(f"Unable to load timer state from {state_path}") from error
            if not isinstance(state, dict):
                raise ValueError(f"Invalid timer state in {state_path}")

            rewarded_followers = state.get("rewarded_followers", [])
            if not isinstance(rewarded_followers, list) or any(
                not isinstance(user_id, str) or not user_id
                for user_id in rewarded_followers
            ):
                raise ValueError(f"Invalid rewarded followers in {state_path}")
            self.rewarded_followers = set(rewarded_followers)

            now = datetime.now(timezone.utc)
            if "remaining_seconds" in state:
                remaining = state["remaining_seconds"]
                if type(remaining) is not int or remaining < 0:
                    raise ValueError(f"Invalid remaining time in {state_path}")
                self.deadline = now + timedelta(seconds=remaining)
            elif "deadline" in state:
                try:
                    deadline = datetime.fromisoformat(state["deadline"])
                except (TypeError, ValueError) as error:
                    raise ValueError(f"Invalid timer deadline in {state_path}") from error
                if deadline.tzinfo is None:
                    raise ValueError(f"Timer deadline in {state_path} must include a timezone")
                remaining = max(
                    0,
                    math.ceil((deadline.astimezone(timezone.utc) - now).total_seconds()),
                )
                self.deadline = now + timedelta(seconds=remaining)
                self.save()
            else:
                raise ValueError(f"Invalid timer state in {state_path}")
        else:
            self.deadline = datetime.now(timezone.utc) + timedelta(hours=6)

    def claim_follow_reward(self, user_id: str) -> bool:
        if not user_id:
            raise ValueError("Follower user ID must not be empty")
        if user_id in self.rewarded_followers:
            return False
        self.rewarded_followers.add(user_id)
        return True

    @property
    def remaining_seconds(self) -> int:
        remaining = (self.deadline - datetime.now(timezone.utc)).total_seconds()
        return max(0, math.ceil(remaining))

    def add_seconds(self, seconds: int) -> None:
        if seconds <= 0:
            raise ValueError("Added timer seconds must be positive")
        now = datetime.now(timezone.utc)
        self.deadline = max(self.deadline, now) + timedelta(seconds=seconds)

    def save(self) -> None:
        temporary_path = self.state_path.with_name(f"{self.state_path.name}.tmp")
        remaining = max(
            0,
            math.floor((self.deadline - datetime.now(timezone.utc)).total_seconds()),
        )
        with temporary_path.open("w", encoding="utf-8") as state_file:
            json.dump({
                "remaining_seconds": remaining,
                "rewarded_followers": sorted(self.rewarded_followers),
            }, state_file)
            state_file.write("\n")
        os.replace(temporary_path, self.state_path)
