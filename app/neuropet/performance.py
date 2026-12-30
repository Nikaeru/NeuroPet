"""Coordinate the pair's route, prerecorded dialogue and optional local variations."""

from __future__ import annotations

import copy
import random
import time
from dataclasses import replace
from typing import TYPE_CHECKING

from .activities import SCRIPTS, TITLES, reward
from .ai import Provider
from .desktop import desktop_areas
from .dialogue import Line, other
from .media import wayland
from .motion import Motion, choreograph
from .play import Play
from .speech import Audio
from .state import NAMES

if TYPE_CHECKING:
    from .controller import DesktopApp


class Performance:
    def __init__(self, app: DesktopApp):
        self.app = app
        self.live = Play(app)
        self.motion: Motion | None = None
        self.last_kind = ""
        self.last_leads: dict[str, str] = {}
        self.slot = 0
        self.paused = False
        self.sounds: dict[int, Audio] = {}
        self.lines: list[Line] = []
        # At most one unused ending per script, never persisted across sessions.
        self.endings: dict[tuple[str, str], tuple[list[Line], list[Audio]]] = {}

    @property
    def active(self) -> bool:
        return self.motion is not None or bool(self.live.mode)

    def held(self) -> None:
        if not self.live.reacting:
            self.stop()

    def start(self, kind: str) -> bool:
        d = self.app
        cfg = d.cfg
        if self.paused or not cfg.activities or cfg.mode not in ("normal", "work"):
            d.panel.status.setText(
                "Включите совместные действия и снимите паузу в обычном режиме или режиме «Работа»."
            )
            return False
        if kind == "climb" and not cfg.climbing:
            d.panel.status.setText("Лазание отключено в разделе «Персонажи».")
            return False
        if (
            self.active
            or wayland()
            or any(not p.isVisible() or p.drag or p.pin is not None for p in d.pets.values())
        ):
            d.panel.status.setText("Для сцены нужны обе фигурки на рабочем столе Windows или X11.")
            return False
        scripts = SCRIPTS[kind]
        if kind == "support" and d.minds["neuro"].wants_care != d.minds["evil"].wants_care:
            lead = "evil" if d.minds["neuro"].wants_care else "neuro"
        elif kind in self.last_leads:
            lead = other(self.last_leads[kind])
        else:
            lead = random.choice(scripts).first
        script = next(item for item in scripts if item.first == lead)
        areas = desktop_areas()
        mapping = {(a.x, a.y, a.width, a.height): a for a in areas}
        screens = {k: mapping[p.area().getRect()] for k, p in d.pets.items()}
        centers = {k: (p.x() + p.width() / 2, p.y() + p.height() / 2) for k, p in d.pets.items()}
        hugs = d.pets[lead].sheet.get("hug", [])
        duration = sum(p.ms for p in hugs) / 1000 if hugs else 4.0
        self.motion = choreograph(
            kind,
            centers,
            screens,
            areas,
            max(p.size_px for p in d.pets.values()),
            cfg.scale / 100,
            cfg.cross_screens,
            lead,
            duration,
            allow_climbing=cfg.climbing,
        )
        if self.motion is None:
            d.panel.status.setText(
                "Сёстры не могут встретиться. Перенесите их на один монитор или уменьшите размер."
            )
            return False
        self.joined = bool(hugs and all(p.sheet.get("idle") for p in d.pets.values()))
        self.set_lines(kind, TITLES[kind], script.lines(d.recordings.by_id))
        d.panel.status.setText(f"{TITLES[kind]} · начинает {NAMES[lead]}")
        return True

    def set_lines(self, kind: str, title: str, lines: list[Line]) -> None:
        d = self.app
        d.jobs.cancel("scene_variant", "scene_audio")
        if d.speaker:
            d.speech.stop()
            d.pets[d.speaker].silent()
            d.speaker = None
        self.kind, self.title = kind, title
        self.elapsed = 0.0
        self.index = 0
        self.lines = lines
        self.sounds = {}
        d.scope = "both"
        d.panel.turn_info.setText(title)
        if lines:
            self.prepare()

    def prepare(self) -> None:
        d = self.app
        cfg = copy.deepcopy(d.cfg)
        if not cfg.activity_voice or (self.live.mode and not cfg.interaction_talk):
            cfg.voice = "off"
        elif cfg.profile == "eco" and cfg.voice == "gpu":
            cfg.voice = "cpu"
        script, pack = list(self.lines), d.pack
        title = self.title
        key = self.kind, script[0].who
        can_vary = bool(cfg.local_model and not cfg.cloud and len(script) == 4)
        prepared = self.endings.pop(key, None) if can_vary else None

        # Never wait for generation before moving. Prepare clips sequentially
        # on the existing IO loop so they cannot compete for the same TTS worker.
        async def variation() -> tuple[list[Line], list[Audio]] | None:
            lines = await Provider(cfg.local_url, cfg.local_model).activity_ending(title, script)
            if not lines:
                return None
            sounds = []
            for line in lines:
                sound = Audio() if cfg.voice == "off" else await d.voices.render(line, pack, cfg)
                if cfg.voice != "off" and not (sound.wav or sound.file):
                    return None
                sounds.append(sound)
            return lines, sounds

        def variant_ready(result: tuple[list[Line], list[Audio]] | None, error: Exception | None):
            if not result:
                return
            if self.index > 2 or not self.active:
                self.endings[key] = result
                return
            # The two alternative lines are an indivisible exchange.
            self.lines[2:] = result[0]
            self.sounds.update({2: result[1][0], 3: result[1][1]})

        def queue(i: int) -> None:
            if not self.active:
                return
            if prepared and i >= 2:
                variant_ready(prepared, None)
                return
            if i == len(script):
                if (
                    can_vary
                    and self.index <= 2
                    and not {"memory", "vision_test", "vision"}.intersection(d.jobs.jobs)
                ):
                    d.jobs.start("scene_variant", variation(), variant_ready)
                return

            def ready(sound: Audio | None, error: Exception | None):
                if i >= self.index:
                    self.sounds[i] = sound or Audio()
                queue(i + 1)

            d.jobs.start("scene_audio", d.voices.render(script[i], pack, cfg), ready)

        if cfg.voice == "off":
            self.sounds = {i: Audio() for i in range(len(script))}
            queue(len(script))
        else:
            queue(0)

    def _follow(self, motion: Motion, now: float) -> None:
        d = self.app
        frames = {k: t.at(self.elapsed) for k, t in motion.tracks.items()}
        hugging = self.joined and all(f.pose == "hug" for f in frames.values())
        for k, frame in frames.items():
            covered = hugging and k != motion.lead
            if hugging and not covered:
                a, b = (f.center for f in frames.values())
                frame = replace(frame, center=((a[0] + b[0]) / 2, a[1]))
            d.pets[k].follow(frame, now, joined=hugging and not covered, covered=covered)

    def advance(self, now: float, dt: float) -> None:
        if not self.active:
            return
        d = self.app
        motion = self.motion
        drafting = bool(d.panel.entry.text().strip())
        if motion and not d.speaker and drafting:
            return
        self.elapsed += dt
        if motion:
            self._follow(motion, now)
            done = self.elapsed >= motion.duration
        else:
            done = self.live.step(now, dt)
        if d.speaker:
            return
        if self.index == len(self.lines):
            if done:
                self.stop(completed=True)
            return
        if drafting and self.live.reacting:
            self.stop()
            return
        due = motion.cues[self.index] if motion else 0
        grace = 8 if self.kind == "result" else 0.75
        if self.elapsed < due or (self.index not in self.sounds and self.elapsed < due + grace):
            return
        line = self.lines[self.index]
        sound = self.sounds.pop(self.index, Audio())
        self.index += 1
        d.speaker = line.who
        d.panel.turn_info.setText(f"{self.title} · {self.index} из {len(self.lines)}")
        d.panel.message(line.who, line.ru, line.en if d.cfg.language_en else "")
        if motion:
            d.history.append({"role": "assistant", "content": f"{NAMES[line.who]}: {line.ru}"})
            del d.history[:-12]
        d.pets[line.who].say(line.ru + ("\n" + line.en if d.cfg.language_en else ""))
        d.last_voice = sound.source
        d.panel.status.setText(f"{NAMES[line.who]} · {sound.source}")
        if not (sound.wav or sound.file):
            sound = Audio(ms=min(7000, max(2000, len(line.ru) * 65)))
        d.speech.play(sound, d.cfg, line.who)

    def stop(self, completed: bool = False) -> None:
        d = self.app
        if not completed:
            d.jobs.cancel("scene_variant")
        if not self.active:
            return
        social = self.live.reacting
        if self.live.mode:
            self.live.close(completed)
            d.panel.status.setText(f"{self.title} · " + ("завершено" if completed else "остановлено"))
        elif completed:
            self.last_kind = self.kind
            self.last_leads[self.kind] = self.motion.lead
            reward(self.kind, d.minds)
            d.show_minds()
            d.panel.status.setText(f"{TITLES[self.kind]} · завершено")
        else:
            d.panel.status.setText(f"{TITLES[self.kind]} · остановлено")
            if self.kind == "hug" and any(p.mode == "hug" for p in d.pets.values()):
                for k, track in self.motion.tracks.items():
                    d.pets[k].follow(track.at(self.motion.duration), time.monotonic())
        self.motion = None
        self.lines.clear()
        self.sounds.clear()
        d.jobs.cancel("scene_audio")
        d.speech.stop()
        d.speaker = None
        d.panel.turn_info.clear()
        for pet in d.pets.values():
            pet.silent()
            if not social:
                pet.release_scene()
        d.plan.reset(time.monotonic(), d.cfg, d.minds)
        if d.to_remember and not d.closed:
            d.remember.start(5000)
