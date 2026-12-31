"""Coordinate background window discovery, per-pet timers and live supports."""

from __future__ import annotations

import asyncio
import math
import sys
import time
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

from PySide6.QtGui import QGuiApplication

from . import win_geometry
from .behavior import bound
from .desktop import desktop_areas
from .dialogue import other
from .ledges import Anchor, Ledge, landing, ledges, make_room, resolve
from .media import wayland
from .motion import Area, Frame, Point
from .play import area_at, center
from .routes import Outing, Trail, solo, solo_delay, together
from .state import NAMES

if TYPE_CHECKING:
    from .controller import DesktopApp


@dataclass
class Solo:
    path: Trail
    kind: str
    time: float = 0


def scan(areas: list[Area], size: int, panel: int = 0, crossing: bool = False) -> list[Ledge]:
    return ledges(win_geometry.windows(panel), areas, size, crossing=crossing)


class Habitat:
    def __init__(self, app: DesktopApp, smoke: bool):
        self.app = app
        self.native = (
            sys.platform == "win32"
            and not smoke
            and QGuiApplication.platformName() not in ("offscreen", "minimal")
        )
        self.edges: list[Ledge] = []
        self.areas: list[Area] = []
        self.rides: dict[str, Anchor] = {}
        self.singles: dict[str, Solo] = {}
        self.due: dict[str, float] = {}
        self.previous: dict[str, str] = {}
        self.next_scan = 0.0
        self.size = 128
        self.failures = 0
        self.previous_edges: list[Ledge] = []
        self.sample_time = 0.0
        self.screens: dict[str, Area] = {}

    def reset(self) -> None:
        self.app.jobs.cancel("geometry")
        self.edges = []
        self.previous_edges = []
        self.screens.clear()
        self.failures = 0
        self.areas = desktop_areas()
        self.size = max(p.size_px for p in self.app.pets.values())
        self.next_scan = 0.0
        self.rides.clear()
        self.singles.clear()
        for k in NAMES:
            self.defer(k, time.monotonic())

    def defer(self, k: str, now: float) -> None:
        cfg = self.app.cfg
        self.due[k] = now + solo_delay(self.app.minds[k], cfg.solo_min, cfg.solo_max, cfg.profile == "eco")

    def poll(self, now: float) -> None:
        d = self.app
        if not self.native or d.closed:
            return
        if (
            not d.cfg.windows
            or d.cfg.mode not in ("normal", "work")
            or d.performance.paused
            or d.performance.live.blocked
        ):
            if "geometry" in d.jobs.jobs:
                d.jobs.cancel("geometry")
            return
        if now < self.next_scan or "geometry" in d.jobs.jobs:
            return
        active = bool(
            self.rides or d.performance.outing or any(s.path.stops for s in self.singles.values())
        )
        self.next_scan = now + (0.05 if active else 0.2)

        def ready(edges: list[Ledge] | None, error: Exception | None):
            if error:
                self.failures += 1
                self.next_scan = time.monotonic() + (0.1 if self.failures < 3 else 3.0)
                if self.failures < 3:
                    return
            else:
                self.failures = 0
            if (edges or []) != self.edges:
                self.sample_time = time.monotonic()
                self.previous_edges, self.edges = self.edges, edges or []

        options = ()
        if QGuiApplication.platformName() == "windows":
            options = (int(d.panel.winId()) if d.panel.isVisible() else 0, d.cfg.cross_screens)
        d.jobs.start("geometry", asyncio.to_thread(scan, self.areas, self.size, *options), ready)

    def smooth(self, frame: Frame, a: Anchor | None, now: float) -> Frame:
        if not a or now - self.sample_time >= 0.05:
            return frame
        e = resolve(a, self.edges)
        old = resolve(a, self.previous_edges)
        if not old or not e or old.area != e.area or e.span != old.span:
            return frame
        start, finish = old.point(a), e.point(a)
        if math.dist(start, finish) > self.size * 0.8:
            return frame
        weight = max(0.0, 1 - (now - self.sample_time) / 0.05)
        x, y = frame.center
        return replace(
            frame, center=(x + (start[0] - finish[0]) * weight, y + (start[1] - finish[1]) * weight)
        )

    def moved_off(self, k: str, at: Anchor | None) -> bool:
        if not at or self.app.cfg.cross_screens or k not in self.screens:
            return False
        e = resolve(at, self.edges)
        return bool(e and e.area != self.screens[k])

    def position(self, k: str) -> Point:
        p = self.app.pets[k]
        x, y = center(p)
        return x - p.contact_offset.x(), y - p.foot_drop() - p.contact_offset.y()

    def trail(self, k: str) -> Trail:
        pt = self.position(k)
        area = area_at(pt, self.areas)
        at = self.rides.get(k)
        if at and (e := resolve(at, self.edges)):
            area, pt = e.area, e.point(at)
        else:
            at = None
        return Trail(
            pt if at else area.limit(pt, self.size / 2), self.app.pets[k].size_px, area, self.edges, at
        )

    def outing(self, kind: str, lead: str) -> Outing | None:
        cfg = self.app.cfg
        stages = sorted(self.areas, key=lambda a: a != area_at(self.position(lead), self.areas))
        for stage in stages:
            result = together(
                kind,
                lead,
                {k: self.trail(k) for k in NAMES},
                stage,
                cfg.climbing,
                cfg.window_jumps,
                cfg.cross_screens,
            )
            if result:
                return result
        return None

    def choices(self) -> set[str]:
        cfg = self.app.cfg
        result = {"rps", "nap"}
        tops = [e for e in self.edges if e.side == "top" and e.span >= self.size]
        if tops:
            result.update(("perch", "tour"))
            if cfg.window_jumps and any(
                e.area == f.area and e.handle != f.handle for e in tops for f in tops
            ):
                result.add("parkour")
            if cfg.climbing and any(
                e.handle == w.handle and not w.horizontal for e in tops for w in self.edges
            ):
                result.add("assist")
        return result

    def cancel(self, k: str | None = None, *, detach: bool = False) -> None:
        for name in (k,) if k else NAMES:
            if detach:
                self.rides.pop(name, None)
                self.screens.pop(name, None)
            if self.singles.pop(name, None):
                self.defer(name, time.monotonic())

    def start_due(self, now: float) -> None:
        d = self.app
        cfg = d.cfg
        if not cfg.activities or wayland():
            return
        for k, p in d.pets.items():
            if k in self.singles or now < self.due[k] or not p.isVisible() or p.mode in ("sleep", "asleep"):
                continue
            t = self.trail(k)
            if self.size > min(t.area.width, t.area.height):
                continue
            partner = other(k)
            target = self.singles.get(partner)
            point = target.path.point if target else self.position(partner)
            kind = solo(t, k, d.minds[k], point, self.previous.get(k, ""), cfg.climbing, cfg.window_jumps)
            self.previous[k] = kind
            self.singles[k] = Solo(t, kind)

    def drop(self, k: str, *, lost: int = 0, floor: bool = False) -> None:
        self.cancel(k, detach=True)
        t = self.trail(k)
        partner = other(k)
        target = self.singles.get(partner)
        occupied = target.path.point if target else self.position(partner)
        dest = (
            None
            if floor
            else landing(
                t.point, t.area, self.edges, self.size, occupied, lost=lost, jumps=self.app.cfg.window_jumps
            )
        )
        if dest:
            pt = resolve(dest, self.edges).point(dest)
            t.travel(
                dest,
                "jump"
                if lost
                and self.app.cfg.window_jumps
                and dest.handle != lost
                and math.dist(pt, t.point) <= 2 * t.size
                else "fall",
            )
        else:
            x = t.point[0]
            y = t.area.floor(self.size / 2)
            if math.dist((x, y), occupied) < self.size * 0.9:
                sides = [
                    t.area.limit((occupied[0] + delta * self.size, y), self.size / 2) for delta in (-1, 1)
                ]
                x = max(sides, key=lambda pt: math.dist(pt, occupied))[0]
            t.travel((x, y), "fall")
        t.hold("sit", 0.34, self.app.pets[k].direction)
        self.singles[k] = Solo(t, "landing")
        self.defer(k, time.monotonic())

    def record(self, k: str, at: Anchor | None) -> None:
        if at:
            self.rides[k] = at
            if e := resolve(at, self.edges):
                self.screens[k] = e.area
        else:
            self.rides.pop(k, None)
            self.screens.pop(k, None)

    def joint(self, scene: Outing, now: float, elapsed: float) -> bool:
        scene.reroute(elapsed, {k: self.position(k) for k in NAMES}, self.edges)
        frames = {k: t.sample(elapsed, self.edges) for k, t in scene.tracks.items()}
        for k, sample in frames.items():
            if sample and self.moved_off(k, sample[1]):
                frames[k] = None
        first, second = frames.values()
        if first and second and first[1] and second[1]:
            edge = resolve(first[1], self.edges)
            if edge and edge == resolve(second[1], self.edges):
                pair = make_room(edge, first[1], second[1], self.size)
                if pair:
                    for k, at in zip(frames, pair):
                        frame = frames[k][0]
                        frames[k] = replace(frame, center=edge.point(at)), at
                else:
                    frames[other(scene.lead)] = None
        for k, sample in frames.items():
            if sample:
                frame, at = sample
                self.record(k, at)
                self.app.pets[k].follow(self.smooth(scene.gesture(k, elapsed, frame), at, now), now)
        if all(frames.values()):
            return True
        self.app.performance.stop()
        for k, sample in frames.items():
            if not sample or k not in self.rides:
                old = self.rides.get(k) or scene.tracks[k].anchor
                self.drop(k, lost=old.handle if old else 0)
        self.app.panel.status.setText("Опора исчезла. Сёстры ищут место для посадки.")
        return False

    def advance(self, k: str, now: float, dt: float) -> bool:
        """Return whether a support or trail owns this pet's position this frame."""
        d = self.app
        p = d.pets[k]
        if p.drag:
            self.cancel(k, detach=True)
            return False
        if d.performance.paused or p.pin is not None or not p.isVisible():
            return False
        if s := self.singles.get(k):
            s.time += dt
            s.path.retarget(s.time, self.position(k), self.edges)
            sample = s.path.sample(s.time, self.edges)
            if sample is None or self.moved_off(k, sample[1]):
                old = self.rides.get(k) or s.path.anchor
                self.drop(k, lost=old.handle if old else 0)
                return True
            frame, at = sample
            self.record(k, at)
            p.follow(self.smooth(frame, at, now), now)
            if s.time >= s.path.time:
                self.singles.pop(k)
                self.defer(k, now)
                m = d.minds[k]
                if s.kind != "landing":
                    m.boredom = bound(m.boredom - 10)
                    m.energy = bound(m.energy + (6 if s.kind == "rest" else -1))
                if not at:
                    p.release_scene()
            return True
        a = self.rides.get(k)
        if not a:
            return False
        e = resolve(a, self.edges)
        if not e or self.moved_off(k, a):
            self.drop(k, lost=a.handle)
            return True
        partner = other(k)
        b = self.rides.get(partner)
        if b and partner not in self.singles and resolve(b, self.edges) == e:
            pair = make_room(e, a, b, self.size)
            if not pair:
                self.drop(k, lost=a.handle)
                return True
            a, self.rides[partner] = pair
        pt = e.point(a)
        self.record(k, e.nearest(pt))
        if e.side == "top":
            mode = "dangle"
            direction = p.direction
        elif e.side == "bottom":
            mode, direction = "ceiling_hold", p.direction
        else:
            mode, direction = "wall_hold", 1 if e.side == "left" else -1
        if p.speaking or (p.mode not in ("dangle", "wall_hold", "ceiling_hold") and now < p.until):
            if p.mode not in ("walk", "jump", "fall", "wall", "ceiling"):
                mode = p.mode
        time_in_pose = now - p.start if p.mode == mode else 0.0
        frame = Frame(pt, mode, direction, time_in_pose, p.pose_index if p.mode == mode else None)
        until = p.until
        p.follow(self.smooth(frame, a, now), now)
        p.until = until
        return True
