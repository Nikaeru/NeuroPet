"""Short-lived feelings and the two relationship scores. No message content is stored here."""

from __future__ import annotations

import random
from dataclasses import dataclass

STYLES = {
    "banter": "Болтовня",
    "challenge": "Спор",
    "team": "Общая идея",
    "care": "Поддержка",
}


def bound(value: float) -> float:
    return max(0.0, min(100.0, value))


@dataclass
class Mind:
    affinity: float = 50
    sister: float = 65
    mood: float = 60
    energy: float = 85
    boredom: float = 0
    irritation: float = 0
    curiosity: float = 60

    def tick(self, dt: float, asleep: bool = False) -> None:
        self.boredom = bound(self.boredom + dt * (-0.5 if asleep else 1 / 6))
        self.energy = bound(self.energy + dt * (0.65 if asleep else -0.028))
        self.irritation = bound(self.irritation - dt * 0.12)
        self.mood = bound(self.mood + (55 + (self.affinity - 50) * 0.3 - self.mood) * min(1, dt * 0.004))
        self.curiosity = bound(self.curiosity + dt * 0.09)

    def event(self, event: str) -> None:
        self.boredom = 0
        if event == "pet":
            self.affinity = bound(self.affinity + 1)
            self.mood = bound(self.mood + 9)
            self.irritation = bound(self.irritation - 16)
        elif event == "drag":
            # A single move is just repositioning. Repeated moves get on her nerves.
            if self.irritation >= 30:
                self.affinity = bound(self.affinity - 1)
            self.irritation = bound(self.irritation + 20)
            self.mood = bound(self.mood - 8)
        elif event == "thanks":
            self.affinity = bound(self.affinity + 1.5)
            self.mood = bound(self.mood + 12)
            self.irritation = bound(self.irritation - 12)
        elif event == "user":
            self.affinity = bound(self.affinity + 0.5)
        self.curiosity = bound(self.curiosity - 8)
        self.energy = bound(self.energy - 1)

    @property
    def feeling(self) -> str:
        if self.energy < 30:
            return "Устала"
        if self.irritation >= 35:
            return "Сердится"
        if self.mood < 43:
            return "Загрустила"
        if self.boredom >= 65:
            return "Скучает"
        if self.mood >= 68:
            return "Радуется"
        if self.curiosity >= 55:
            return "Любопытна"
        return "Спокойна"

    @property
    def wants_care(self) -> bool:
        return self.feeling in ("Устала", "Сердится", "Загрустила")

    def tone(self) -> str:
        cue = {
            "Устала": "Ты устала. Скажи коротко и тихо, без бурных восклицаний.",
            "Сердится": "Ты раздражена. Отвечай сдержанно и без обидных выпадов.",
            "Загрустила": "Тебе немного грустно. Оставь место для тёплого ответа.",
            "Скучает": "Тебе скучно. Предложи необычный поворот темы.",
            "Радуется": "Ты в отличном настроении. Поделись радостью в своей манере.",
            "Любопытна": "Тебе интересны детали. Зацепись за одну из них.",
            "Спокойна": "Говори спокойно и непринуждённо.",
        }[self.feeling]
        if self.affinity >= 70:
            cue += " С человеком ты давно на короткой ноге, можешь шутить по-дружески."
        elif self.affinity < 40:
            cue += " С человеком пока держи дистанцию, без фамильярности."
        if self.sister >= 75:
            cue += " Сестре ты доверяешь и охотно подхватываешь её шутки."
        elif self.sister < 50:
            cue += " С сестрой есть разногласия. Попробуй найти точку согласия."
        return cue

    def rest_action(self) -> tuple[str, float, str]:
        if self.energy < 18:
            return "sleep", 45.0, "sleepy"
        if self.energy < 30:
            return "sit", random.uniform(5, 9), "sleepy"
        if self.wants_care:
            return "sit", random.uniform(2, 5), "annoyed" if self.irritation >= 35 else "neutral"
        lively = self.mood >= 68
        mode = random.choices(
            ["walk", "idle", "sit", "wink"], [2 + self.boredom / 24, 4, 3, 3 if lively else 1]
        )[0]
        return mode, random.uniform(2, 7), "happy" if lively else "neutral"

    def describe(self) -> str:
        return (
            f"{self.feeling}. Настроение {self.mood:.0f}, энергия {self.energy:.0f}, скука {self.boredom:.0f}, "
            f"симпатия к человеку {self.affinity:.0f}, близость к сестре {self.sister:.0f}, "
            f"раздражение {self.irritation:.0f}, любопытство {self.curiosity:.0f} из 100."
        )


def choose_style(minds: dict[str, Mind], previous: str = "") -> str:
    if any(m.wants_care or m.sister < 50 for m in minds.values()):
        return "care"
    if previous != "team" and (
        previous == "challenge" or all(m.sister >= 75 or m.mood >= 68 for m in minds.values())
    ):
        return "team"
    if previous != "challenge" and any(m.boredom >= 32 or m.mood >= 68 for m in minds.values()):
        return "challenge"
    return "banter"


def exchange(speaker: Mind, listener: Mind, style: str, index: int, total: int) -> None:
    """Apply an actual turn once. A queued or cancelled reply has no social effects."""
    speaker.event("sister")
    listener.boredom = 0
    if index == 1 and style != "care":
        return
    if style == "care":
        listener.mood = bound(listener.mood + 7)
        listener.irritation = bound(listener.irritation - 14)
        listener.sister = bound(listener.sister + 1.5)
    elif style == "challenge" and index < total:
        if listener.irritation >= 30:
            listener.sister = bound(listener.sister - 1)
            listener.mood = bound(listener.mood - 3)
        else:
            listener.curiosity = bound(listener.curiosity + 14)
        listener.irritation = bound(listener.irritation + 5)
    elif style == "team":
        listener.mood = bound(listener.mood + 4)
        listener.sister = bound(listener.sister + 1)
    elif style == "banter":
        listener.sister = bound(listener.sister + (-0.5 if listener.irritation >= 35 else 0.35))
    if index == total and style == "challenge":
        for participant in (speaker, listener):
            participant.irritation = bound(participant.irritation - 8)
            participant.mood = bound(participant.mood + 3)
