"""Coordinate the pair's route, prerecorded dialogue and optional local variations."""

from __future__ import annotations

import copy
import math
import random
import time
from dataclasses import replace
from typing import TYPE_CHECKING

from . import outings
from .activities import SCRIPTS, TITLES, pick_activity, reward
from .desktop import desktop_areas
from .dialogue import Line, other
from .media import wayland
from .motion import Motion, choreograph
from .play import Play, Scoreboard
from .routes import Outing
from .speech import Audio
from .state import NAMES

if TYPE_CHECKING:
    from .controller import DesktopApp


class Performance:
    def __init__(self, app: DesktopApp):
        self.app = app
        self.live = Play(app)
        self.motion: Motion | None = None
        self.outing: Outing | None = None
        self.invitation: outings.Invitation | None = None
        self.board: Scoreboard | None = None
        self.last_host = ""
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
        return bool(self.motion or self.live.mode or self.outing or self.invitation)

    def held(self) -> None:
        if not self.live.reacting:
            self.stop()

    def automatic(self) -> bool:
        d = self.app
        who = d.plan.lead(d.minds)
        if who == self.last_host:
            who = other(who)
        self.last_host = who
        kind = outings.propose(who, d.minds, self.last_kind, d.habitat.choices(), d.cfg.climbing)
        if kind in outings.TITLES and not d.habitat.outing(kind, who):
            kind = pick_activity(d.minds, self.last_kind, d.cfg.climbing)
        if not d.cfg.invitations:
            return self.start(kind, who)
        self.invitation = offer = outings.invite(who, kind, d.minds[other(who)])
        titles = {**TITLES, **outings.TITLES}
        title = f"{NAMES[who]} приглашает · {titles[kind]}"
        if offer.choice != kind:
            title += f" → {titles[offer.choice]}" if offer.choice else " · отказ"
        self.set_lines("invite", title, offer.lines(d.recordings.by_id))
        d.panel.status.setText(title)
        return True

    def start(self, kind: str, host: str = "") -> bool:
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
        if kind in outings.TITLES:
            lead = host or (
                other(self.last_leads[kind]) if kind in self.last_leads else random.choice(list(NAMES))
            )
            self.outing = scene = d.habitat.outing(kind, lead)
            if not scene:
                detail = {
                    "parkour": "Нужны два окна с местом для обеих сестёр на одном мониторе и разрешение на прыжки.",
                    "assist": "Нужны свободный верхний угол окна, место сбоку и разрешение на лазание.",
                    "rps": "Перенесите сестёр на один монитор или уменьшите размер.",
                    "nap": "Перенесите сестёр на один монитор или уменьшите размер.",
                }.get(kind, "Нужно окно со свободным верхним краем для обеих сестёр.")
                if not cfg.windows and kind not in ("rps", "nap"):
                    detail = "Включите площадки на окнах в разделе «Персонажи»."
                d.panel.status.setText(detail)
                return False
            d.habitat.cancel()
            if kind in ("parkour", "rps"):
                self.board = Scoreboard()
            self.set_lines(
                kind, outings.TITLES[kind], outings.dialogue(kind, lead, scene.winner, d.recordings.by_id)
            )
            d.panel.status.setText(f"{self.title} · начинает {NAMES[lead]}")
            return True
        scripts = SCRIPTS[kind]
        if host:
            lead = host
        elif kind == "support" and d.minds["neuro"].wants_care != d.minds["evil"].wants_care:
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
        d.habitat.cancel(detach=True)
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
        self.waiting_since = None
        self.lines = lines
        self.sounds = {}
        d.scope = "both"
        d.panel.turn_info.setText(title)
        if lines:
            self.prepare()

    def prepare(self, revised: bool = False) -> None:
        d = self.app
        cfg = copy.deepcopy(d.cfg)
        if not cfg.activity_voice or (self.live.mode and not cfg.interaction_talk):
            cfg.voice = "off"
        elif cfg.profile == "eco" and cfg.voice == "gpu":
            cfg.voice = "cpu"
        script, pack = list(self.lines), d.pack
        title = self.title
        key = self.kind, script[0].who
        can_vary = bool(
            not revised
            and cfg.local_model
            and not cfg.cloud
            and len(script) in (4, 6)
            and not d.links.unavailable(cfg.local_url, cfg.local_model)
        )
        api = d.links.provider(cfg.local_url, cfg.local_model) if can_vary else None
        prepared = self.endings.pop(key, None) if can_vary else None

        # Never wait for generation before moving. Prepare clips sequentially
        # on the existing IO loop so they cannot compete for the same TTS worker.
        async def variation() -> tuple[list[Line], list[Audio]] | None:
            lines = await api.activity_ending(title, script[:4])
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
            if api and not prepared:
                d.links.report(api, error)
            if not result:
                return
            if self.index > 2 or not self.active:
                self.endings[key] = result
                return
            # The two alternative lines are an indivisible exchange.
            self.lines[2:4] = result[0]
            self.sounds.update({2: result[1][0], 3: result[1][1]})

        def queue(i: int) -> None:
            if not self.active:
                return
            if revised and i < len(script) and (i < self.index or i in self.sounds):
                queue(i + 1)
                return
            if prepared and i == 2:
                variant_ready(prepared, None)
                queue(4)
                return
            if i == len(script):
                if (
                    can_vary
                    and not prepared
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
            if prepared:
                variant_ready(prepared, None)
            else:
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
        scene = self.outing
        if (motion or scene or self.invitation) and not d.speaker and drafting:
            if scene:
                d.habitat.joint(scene, now, self.elapsed)
            return
        self.elapsed += dt
        if self.invitation:
            for k, pet in d.pets.items():
                if not d.habitat.advance(k, now, dt):
                    pet.face(d.pets[other(k)])
                    pet.tick(now, dt, d.minds[k], paused=True)
            done = True
        elif scene:
            winner = scene.winner
            if not d.habitat.joint(scene, now, self.elapsed):
                return
            if scene.winner != winner:
                self.lines[4:] = outings.dialogue(scene.kind, scene.lead, scene.winner, d.recordings.by_id)[
                    4:
                ]
                for i in (4, 5):
                    self.sounds.pop(i, None)
                d.jobs.cancel("scene_audio", "scene_variant")
                self.prepare(revised=True)
            if self.board:
                remaining = max(0, math.ceil(scene.finish - self.elapsed))
                self.board.display(
                    *scene.scores(self.elapsed), remaining, scene.tracks[scene.lead].area, scene.winner
                )
            done = self.elapsed >= scene.duration
        elif motion:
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
        route = motion or scene
        due = route.cues[self.index] if route else 0
        if self.elapsed < due:
            return
        if self.index not in self.sounds:
            if self.waiting_since is None:
                self.waiting_since = max(due, self.elapsed - dt)
            grace = 8 if self.kind == "result" else 3
            if self.elapsed - self.waiting_since < grace:
                return
        self.waiting_since = None
        line = self.lines[self.index]
        sound = self.sounds.pop(self.index, Audio())
        self.index += 1
        d.speaker = line.who
        d.panel.turn_info.setText(f"{self.title} · {self.index} из {len(self.lines)}")

        def display_line():
            d.panel.message(line.who, line.ru, line.en if d.cfg.language_en else "")
            if route:
                d.history.append({"role": "assistant", "content": f"{NAMES[line.who]}: {line.ru}"})
                del d.history[:-12]
            d.pets[line.who].say(line.ru + ("\n" + line.en if d.cfg.language_en else ""))

        d.last_voice = sound.source
        d.panel.status.setText(f"{NAMES[line.who]} · {sound.source}")
        if not (sound.wav or sound.file):
            sound = Audio(ms=min(7000, max(2000, len(line.ru) * 65)))
        d.speech.play(sound, d.cfg, line.who, display_line)

    def stop(self, completed: bool = False) -> None:
        d = self.app
        if not completed:
            d.jobs.cancel("scene_variant")
        if not self.active:
            return
        social = self.live.reacting
        offer = self.invitation
        if self.board:
            self.board.hide()
            self.board.deleteLater()
            self.board = None
        if offer:
            if completed and not offer.choice:
                d.panel.status.setText("Сейчас у каждой свои планы.")
        elif self.live.mode:
            self.live.close(completed)
            d.panel.status.setText(f"{self.title} · " + ("завершено" if completed else "остановлено"))
        elif completed:
            self.last_kind = self.kind
            self.last_leads[self.kind] = (self.motion or self.outing).lead
            reward(self.kind, d.minds)
            d.show_minds()
            result = ""
            if self.outing and self.kind in ("rps", "parkour"):
                a, b = self.outing.scores(self.outing.finish)
                result = f" · Neuro {a} — Evil {b}"
            d.panel.status.setText(f"{self.title} · завершено{result}")
        else:
            d.panel.status.setText(f"{self.title} · остановлено")
            if self.kind == "hug" and any(p.mode == "hug" for p in d.pets.values()):
                for k, track in self.motion.tracks.items():
                    d.pets[k].follow(track.at(self.motion.duration), time.monotonic())
        self.motion = self.outing = self.invitation = None
        self.lines.clear()
        self.sounds.clear()
        d.jobs.cancel("scene_audio")
        d.speech.stop()
        d.speaker = None
        d.panel.turn_info.clear()
        for pet in d.pets.values():
            pet.silent()
            if not social and not offer:
                if not completed or pet.who not in d.habitat.rides:
                    pet.release_scene()
                d.habitat.defer(pet.who, time.monotonic())
        if completed and offer and offer.choice and not d.closed:
            host = offer.who if offer.choice == offer.proposal else other(offer.who)
            if self.start(offer.choice, host):
                return
        d.plan.reset(time.monotonic(), d.cfg, d.minds)
        if d.to_remember and not d.closed:
            d.remember.start(5000)
