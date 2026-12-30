"""Short-lived decisions for desktop observations. No conversation or memory imports."""

from __future__ import annotations

import re
from dataclasses import dataclass

from .dialogue import ALIASES, Line, decoded, other, parse_line
from .state import NAMES, SENSITIVE

ACTIVITIES = {
    "code": ("curious", "sit"),
    "reading": ("curious", "sit"),
    "art": ("happy", "wink"),
    "game": ("surprised", "jump"),
    "video": ("playful", "wave"),
    "work": ("curious", "idle"),
    "other": ("neutral", "idle"),
}
LOOK = re.compile(
    r"^(?:посмотри(?:те)?(?:\s+на\s+экран)?|взгляни(?:те)?\s+на\s+экран|look(?:\s+at\s+the\s+screen)?)\b[\s,:.!?—-]*",
    re.I,
)


def screen_question(text: str) -> str | None:
    """An empty question requests a general description. None is a chat message."""
    content = ALIASES.sub("", text.strip()).strip()
    match = LOOK.match(content)
    if match:
        return content[match.end() :].strip()[:360]
    if re.match(
        r"^что\s+(?:(?:ты видишь|вы видите|видно|происходит|сейчас|у меня)\s+)*(?:на (?:мо[её]м )?экране|я делаю)\b",
        content,
        re.I,
    ):
        return content[:360]
    return None


@dataclass(frozen=True)
class Observation:
    line: Line
    activity: str


def parse_observation(who: str, raw: str) -> Observation | None:
    obj = decoded(raw)
    if obj.get("skip", False) is not False or obj.get("sensitive", False) is not False:
        return None
    line = parse_line(who, raw)
    if not line:
        raise ValueError("Нет двуязычного описания")
    if SENSITIVE.search(line.en) or SENSITIVE.search(line.ru):
        return None
    activity = str(obj.get("activity", "other"))
    if activity not in ACTIVITIES:
        activity = "other"
    emotion, action = ACTIVITIES[activity]
    return Observation(Line(who, line.en, line.ru, emotion, action), activity)


class Reactions:
    """Only keep the activity category, speaker and time until permission is revoked."""

    def __init__(self):
        self.clear()

    def clear(self):
        self.last_activity = ""
        self.last_who = ""
        self.last_time = float("-inf")
        self.failures = 0

    def speaker(self, requested: str) -> str:
        return requested if requested in NAMES else other(self.last_who or "evil")

    def ready(self, now: float, cooldown: int) -> bool:
        return now - self.last_time >= cooldown

    def accept(self, observation: Observation, now: float, cooldown: int, manual: bool) -> bool:
        if not manual:
            gap = max(cooldown, 300) if observation.activity == self.last_activity else cooldown
            if not self.ready(now, gap):
                return False
        self.last_activity = observation.activity
        self.last_who = observation.line.who
        self.last_time = now
        return True
