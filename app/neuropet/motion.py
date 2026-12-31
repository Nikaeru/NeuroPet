"""Two synchronized tracks in logical desktop coordinates. No Qt or wall clock."""

from __future__ import annotations

import math
from dataclasses import dataclass

Point = tuple[float, float]


@dataclass(frozen=True)
class Area:
    x: int
    y: int
    width: int
    height: int
    scale: float = 1.0
    native: Point | None = None

    @property
    def origin(self) -> Point:
        return self.native or (self.x, self.y)

    def limit(self, point: Point, radius: float) -> Point:
        return (
            min(self.x + self.width - radius, max(self.x + radius, point[0])),
            min(self.y + self.height - radius, max(self.y + radius, point[1])),
        )

    def floor(self, radius: float) -> float:
        return self.y + self.height - radius


@dataclass(frozen=True)
class Gate:
    exit: Point
    entry: Point
    axis: int
    direction: int


def passage(a: Area, b: Area, radius: float) -> Gate | None:
    """Match physical edges, then project a shared landing point into both Qt screens."""

    def end(area: Area, axis: int) -> float:
        return area.origin[axis] + (area.width, area.height)[axis] * area.scale

    tolerance = 1 if a.scale % 1 or b.scale % 1 else 0
    for axis in (0, 1):
        across = 1 - axis
        if abs(end(a, axis) - b.origin[axis]) <= tolerance:
            direction = 1
        elif abs(a.origin[axis] - end(b, axis)) <= tolerance:
            direction = -1
        else:
            continue
        low = max(s.origin[across] + radius * s.scale for s in (a, b))
        high = min(end(s, across) - radius * s.scale for s in (a, b))
        if high < low:
            continue

        def edge(s: Area, sign: int) -> Point:
            pos = [float(s.x), float(s.y)]
            pos[across] += (high - s.origin[across]) / s.scale
            pos[axis] += (s.width, s.height)[axis] - radius if sign > 0 else radius
            return pos[0], pos[1]

        return Gate(edge(a, direction), edge(b, -direction), axis, direction)
    return None


@dataclass(frozen=True)
class Frame:
    center: Point
    pose: str
    direction: int
    elapsed: float
    index: int | None = None


@dataclass(frozen=True)
class Leg:
    start: float
    duration: float
    source: Point
    target: Point
    pose: str
    direction: int
    snap: bool = False
    lift: float = 0

    def frame(self, time: float) -> Frame:
        elapsed = max(0.0, min(time - self.start, self.duration))
        t = elapsed / self.duration
        if self.snap:
            fraction = float(t >= 0.5)
        elif self.pose == "jump" and self.lift:
            fraction = t
        elif self.pose == "fall":
            fraction = t * t
        else:
            # 15% acceleration, cruise, then brake. Keep long runs nearly uniform.
            edge = 0.15
            if t < edge:
                fraction = t * t / (2 * edge)
            elif t > 1 - edge:
                fraction = 1 - edge - (1 - t) ** 2 / (2 * edge)
            else:
                fraction = t - edge / 2
            fraction /= 1 - edge
        x, y = (a + (b - a) * fraction for a, b in zip(self.source, self.target))
        y -= 4 * self.lift * t * (1 - t)
        descending = self.target[1] - self.source[1] + 4 * self.lift * (2 * t - 1) > 0
        pose = "fall" if self.lift and descending else self.pose
        return Frame((x, y), pose, self.direction, elapsed)


class Track:
    def __init__(self, point: Point, scale: float):
        self.point = point
        self.scale = scale
        self.time = 0.0
        self.legs: list[Leg] = []

    def go(
        self,
        target: Point,
        pose: str,
        duration: float | None = None,
        direction: int = 0,
        *,
        snap: bool = False,
        lift: float = 0,
    ) -> None:
        distance = math.dist(self.point, target)
        if duration is None:
            if distance < 0.5:
                return
            speed = {"walk": 82, "run": 202, "dash": 300, "ceiling": 140}.get(pose, 160)
            duration = (
                math.sqrt(2 * distance / (1100 * self.scale))
                if pose == "fall"
                else max(0.25, distance / (speed * self.scale))
            )
        if duration <= 0:
            return
        facing = direction or (1 if target[0] >= self.point[0] else -1)
        self.legs.append(Leg(self.time, duration, self.point, target, pose, facing, snap, lift))
        self.time += duration
        self.point = target

    def hold(self, pose: str, seconds: float, facing: int) -> None:
        self.go(self.point, pose, seconds, facing)

    def at(self, time: float) -> Frame:
        for leg in self.legs:
            if time < leg.start + leg.duration:
                return leg.frame(time)
        return Frame(self.point, "idle", self.legs[-1].direction, time - self.time)


@dataclass(frozen=True)
class Motion:
    tracks: dict[str, Track]
    cues: tuple[float, float, float, float]
    lead: str

    @property
    def duration(self) -> float:
        return max(track.time for track in self.tracks.values())


def cross(track: Track, gate: Gate, source: Area, dest: Area, radius: float) -> None:
    x, y = gate.exit
    nx, ny = gate.entry
    track.go((x, source.floor(radius)), "dash")
    side = gate.direction if gate.axis == 0 else 1
    track.go((x, y), "wall", direction=side)
    # Windows may leave a logical gap between displays with different DPI.
    track.go(
        (nx, ny),
        "run" if gate.axis == 0 else "wall",
        0.48,
        side,
        snap=source.scale != dest.scale or math.dist(gate.exit, gate.entry) > 2 * radius + 1,
    )
    track.go((nx, dest.floor(radius)), "wall_down", direction=-side)


def choreograph(
    kind: str,
    positions: dict[str, Point],
    screens: dict[str, Area],
    areas: list[Area],
    size: int,
    scale: float,
    allow_cross: bool,
    lead: str,
    hug_duration: float = 4,
    allow_climbing: bool = True,
) -> Motion | None:
    """Plan a finite encounter. Never jump between unrelated display rectangles."""
    r = size / 2
    stage = screens[lead]
    if any(a.width < size or a.height < size for a in screens.values()):
        return None
    tracks = {k: Track(screens[k].limit(p, r), scale) for k, p in positions.items()}
    for k, t in tracks.items():
        area = screens[k]
        t.go((t.point[0], area.floor(r)), "fall")
        if area != stage:
            gate = passage(area, stage, r) if allow_cross else None
            if not gate or (
                not allow_climbing
                and (
                    gate.axis != 0
                    or abs(gate.exit[1] - area.floor(r)) > 0.5
                    or abs(gate.entry[1] - stage.floor(r)) > 0.5
                )
            ):
                return None
            cross(t, gate, area, stage, r)

    left, right = sorted(tracks, key=lambda k: tracks[k].point[0])
    a, b = tracks[left], tracks[right]
    floor = stage.floor(r)
    lo, hi = stage.x + r, stage.x + stage.width - r
    gap = min(size * 1.12, hi - lo)
    if gap < size * 0.8:
        return None
    midpoint = (a.point[0] + b.point[0]) / 2
    sign = 1 if midpoint <= (lo + hi) / 2 else -1
    start = min(hi - gap, max(lo, midpoint - gap / 2))
    outside = None
    if allow_cross and kind in ("walk", "chase") and len(set(screens.values())) == 1:
        for area in areas:
            if area == stage or area.width < size * 2.5:
                continue
            gate = passage(stage, area, r)
            if (
                gate
                and gate.axis == 0
                and area.scale == stage.scale
                and floor == area.floor(r)
                and abs(gate.entry[0] - gate.exit[0]) <= size + 1
            ):
                sign = gate.direction
                outside = area
                break
    if kind == "climb":
        if not allow_climbing or stage.height < 2.5 * size or hi - lo < gap * 1.5:
            return None
        sign = -1 if tracks[lead] is a else 1
        start = lo if sign < 0 else hi - gap
    elif kind in ("walk", "chase") and not outside:
        start = (
            min(start, lo + (hi - lo - gap) * 0.3)
            if sign > 0
            else max(start, hi - gap - (hi - lo - gap) * 0.3)
        )
    # Start both approach legs together, preserving their left-to-right order.
    sync = max(a.time, b.time)
    for t, face in ((a, 1), (b, -1)):
        t.hold("idle", sync - t.time, face)
    approach = max(abs(a.point[0] - start), abs(b.point[0] - start - gap))
    duration = max(0.5, approach / (215 * scale))
    for t, x, face in ((a, start, 1), (b, start + gap, -1)):
        dx = abs(x - t.point[0])
        t.go((x, floor), "run" if dx > size else "walk" if dx >= 1 else "idle", duration)
        t.hold("wink" if t is tracks[lead] else "idle", 0.7, face)
    begin = a.time
    front, back = (b, a) if sign > 0 else (a, b)
    if kind in ("walk", "chase"):
        limit = hi if sign > 0 else lo
        if outside:
            limit = outside.x + outside.width - r if sign > 0 else outside.x + r
        room = abs(limit - front.point[0])
        distance = min(room, scale * (680 if kind == "walk" else 1150))
        if outside:
            distance = min(room, abs((hi if sign > 0 else lo) - front.point[0]) + size + gap + scale * 200)
        walk = kind == "walk"
        seconds = max(3.0, distance / ((100 if not outside else 180) * scale if walk else 240 * scale))
        for t in (front, back):
            x = t.point[0] + sign * distance
            delay = 0 if walk or t is front else 0.65
            t.hold("wink", delay, sign)
            t.go((x, floor), "walk" if walk else "dash", seconds - delay)
            t.hold("wave" if t is front else "wink", 1.3, -sign if t is front else sign)
            if not walk:
                # The pursuer becomes the leader on the return leg.
                t.go(t.point, "jump", 0.7, -sign, lift=min(68 * scale, stage.height - size))
                delay = 0.5 if t is front else 0
                t.hold("idle", delay, -sign)
                t.go((x - sign * distance, floor), "run", seconds - delay)
    elif kind == "climb":
        wall = hi if sign > 0 else lo
        roof = stage.y + r
        traverse = min(hi - lo, max(gap * 1.8, 620 * scale))
        speed = 155 * scale
        for t, offset in ((front, 0), (back, gap)):
            if offset:
                t.hold("wave", offset / speed, sign)
                t.go((wall, floor), "run", offset / speed)
            t.hold("wall_hold", 0.6, sign)
            t.go((wall, roof), "wall", (floor - roof) / speed, sign)
            t.hold("ceiling_hold", 0.6, -sign)
            x = wall - sign * (traverse - offset)
            t.go((x, roof), "ceiling", (traverse - offset) / speed)
            t.hold("ceiling_hold", 1.3, -sign)
            t.go((x, floor), "fall", direction=-sign)
            t.hold("sit", 1.0, -sign)
    elif kind == "hug":
        for t, face in ((a, 1), (b, -1)):
            t.go((t.point[0] + face * gap * 0.26, floor), "walk", 1.3)
            t.hold("hug", hug_duration, face)
            t.go((t.point[0] - face * gap * 0.26, floor), "walk", 1.0, face)
            t.hold("blush", 1.7, face)
    elif kind == "dance":
        for t, face in ((a, 1), (b, -1)):
            t.hold("dance", 8.64, face)
            t.hold("wink", 1.1, face)
    elif kind == "support":
        for t, face in ((a, 1), (b, -1)):
            t.hold("wave" if t is tracks[lead] else "sit", 1.8, face)
            t.hold("listen" if t is tracks[lead] else "sit_blush", 5.36, face)
            t.hold("sit", 2.5, face)
    else:
        raise ValueError("Unknown activity")
    end = max(a.time, b.time)
    for t, face in ((a, 1), (b, -1)):
        t.hold("wink" if t is tracks[lead] else "idle", end - t.time + 1.6, face)
    if kind == "climb":
        roof_time = next(leg.start for leg in front.legs if leg.pose == "ceiling")
        drop = next(leg.start for leg in back.legs if leg.pose == "fall" and leg.start > roof_time)
        cues = (begin + 0.6, min(begin + 2.2, roof_time - 0.1), roof_time, drop)
    else:
        cues = (0, begin, begin + (end - begin) * 0.45, end - 0.5)
    return Motion(tracks, cues, lead)
