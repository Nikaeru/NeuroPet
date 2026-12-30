"""Input gestures and real-time games. Coordinates are logical desktop pixels."""

from __future__ import annotations

import math
import random
from dataclasses import dataclass, field

from .behavior import Mind, bound
from .dialogue import other
from .motion import Area, Frame, Point, Track, cross, passage


def limit(x: float, low: float, high: float) -> float:
    return max(low, min(x, high))


def approach(source: Point, destination: Point, distance: float) -> Point:
    gap = math.dist(source, destination)
    if gap <= distance:
        return destination
    x, y = source
    return (x + (destination[0] - x) * distance / gap, y + (destination[1] - y) * distance / gap)


@dataclass
class Stroke:
    lean: float = 0
    pressure: float = 0
    last_x: float = 0
    last_time: float = 0

    def sample(self, x: float, width: int, right: bool, now: float) -> int:
        dt = limit(now - self.last_time, 1 / 120, 0.08)
        velocity = abs(x - self.last_x) / max(1, width) / dt if self.last_time else 0
        self.last_time, self.last_x = now, x
        # A low-pass response keeps the head slightly behind the hand.
        target = limit((x / width - 0.5) * 3, -1, 1)
        self.lean += (target - self.lean) * (1 - math.exp(-dt * 20))
        self.pressure += (min(2, velocity * 1.6) - self.pressure) * (1 - math.exp(-dt * 16))
        col = 4 + round(self.lean * 4) * (-1 if right else 1)
        return 3 * col + round(self.pressure)


@dataclass
class Attention:
    who: str = ""
    since: float = 0
    next_chat: float = 0
    greeted: bool = False

    def clear(self) -> None:
        self.who = ""
        self.greeted = False

    def observe(self, near: str, now: float) -> bool:
        if near != self.who:
            self.who, self.since, self.greeted = near, now, False
        if not near or self.greeted or now - self.since < 0.7 or now < self.next_chat:
            return False
        self.next_chat = now + 30
        self.greeted = True
        return True


def sharing_chance(who: str, minds: dict[str, Mind]) -> float:
    m = minds[who]
    chance = 0.75 if who == "neuro" else 0.25
    return limit(
        chance
        + (m.sister - 65) * 0.004
        + (0.15 if minds[other(who)].wants_care else 0)
        - m.irritation * 0.002,
        0.05,
        0.97,
    )


@dataclass
class Runner:
    area: Area
    pos: Point
    size: int
    direction: int = 1
    pose: str = "idle"
    elapsed: float = 0
    index: int | None = None
    route: Track | None = None
    destination: Area | None = None
    progress: float = 0
    jump: tuple[Point, Point] | None = None
    cooldown: float = 0

    @property
    def r(self) -> float:
        return self.size / 2

    def frame(self) -> Frame:
        return Frame(self.pos, self.pose, self.direction, self.elapsed, self.index)

    def act(self, pose: str, dt: float, direction: int = 0, index: int | None = None) -> None:
        self.elapsed = self.elapsed + dt if self.pose == pose else 0
        self.pose, self.direction, self.index = pose, direction or self.direction, index

    def face(self, x: float) -> int:
        return self.direction if abs(x - self.pos[0]) < 3 else 1 if x > self.pos[0] else -1

    def ground(self, x: float, dt: float, speed: float) -> None:
        target = self.area.limit((x, self.area.floor(self.r)), self.r)
        if abs(self.pos[1] - target[1]) > 0.5:
            self.pos = approach(self.pos, (self.pos[0], target[1]), dt * self.size * 4)
            self.act("fall", dt)
            return
        direction = self.face(x)
        self.pos = approach(self.pos, target, speed * dt)
        self.act("idle" if self.pos == target else "run" if speed > self.size else "walk", dt, direction)

    def travel(self, dest: Area, dt: float, allowed: bool, climb: bool) -> bool:
        """Return True while the runner is occupied or the target is unreachable."""
        if not self.route:
            if self.area == dest:
                return False
            gate = (
                passage(self.area, dest, self.r)
                if allowed and min(dest.width, dest.height) > self.size
                else None
            )
            if not gate or (
                not climb
                and (
                    gate.axis != 0
                    or gate.exit[1] != self.area.floor(self.r)
                    or gate.entry[1] != dest.floor(self.r)
                )
            ):
                self.ground(self.pos[0], dt, self.size)
                self.act("look", dt, self.face(dest.x + dest.width / 2))
                return True
            track = Track(self.pos, self.size / 112)
            track.go((self.pos[0], self.area.floor(self.r)), "fall")
            cross(track, gate, self.area, dest, self.r)
            self.route, self.destination, self.progress = track, dest, 0
        self.progress += dt
        f = self.route.at(self.progress)
        self.pos, self.pose, self.direction, self.elapsed, self.index = (
            f.center,
            f.pose,
            f.direction,
            f.elapsed,
            None,
        )
        if self.progress >= self.route.time:
            self.area = self.destination
            self.route = self.destination = None
        return True

    def chase(self, target: Point, dt: float, climbing: bool) -> None:
        """Run along the shorter perimeter arc, then leap out and return to it."""
        self.cooldown = max(0, self.cooldown - dt)
        if self.jump:
            self.progress += dt
            origin, apex = self.jump
            u = min(1, self.progress / 0.78)
            f = 4 * u * (1 - u)
            self.pos = (origin[0] + (apex[0] - origin[0]) * f, origin[1] + (apex[1] - origin[1]) * f)
            self.act("jump" if u < 0.5 else "fall", dt)
            if u >= 1:
                self.jump = None
                self.cooldown = 0.35
            return
        a = self.area
        left, right = a.x + self.r, a.x + a.width - self.r
        top, floor = a.y + self.r, a.floor(self.r)
        w, h = right - left, floor - top
        length = 2 * (w + h)
        speed = self.size * 3.4

        def nearest(p: Point) -> tuple[float, Point]:
            x, y = a.limit(p, self.r)
            edges = [(x - left, (x, floor))]
            if climbing:
                edges.extend(
                    (
                        (w + floor - y, (right, y)),
                        (w + h + right - x, (x, top)),
                        (length - floor + y, (left, y)),
                    )
                )
            return min(edges, key=lambda pair: math.dist(pair[1], p))

        start, edge = nearest(self.pos)
        end, landing = nearest(target)
        if math.dist(edge, self.pos) > 1:
            self.pos = approach(self.pos, edge, speed * dt)
            self.act("fall", dt)
            return
        delta = end - start
        if climbing and abs(delta) > length / 2:
            delta -= math.copysign(length, delta)
        step = limit(delta, -speed * dt, speed * dt)
        s = (start + step) % length
        if s <= w:
            self.pos = (left + s, floor)
            self.act(
                "dash" if step else "reach", dt, 1 if step > 0 else -1 if step else self.face(target[0])
            )
        elif s <= w + h:
            self.pos = (right, floor - (s - w))
            self.act("wall" if step > 0 else "wall_down" if step else "wall_hold", dt, 1)
        elif s <= 2 * w + h:
            self.pos = (right - (s - w - h), top)
            self.act("ceiling" if step else "ceiling_hold", dt, -1 if step > 0 else 1)
        else:
            self.pos = (left, top + s - 2 * w - h)
            self.act("wall_down" if step > 0 else "wall" if step else "wall_hold", dt, -1)
        if (
            not self.cooldown
            and math.dist(landing, self.pos) < self.r
            and math.dist(self.pos, target) > self.r
        ):
            goal = a.limit(target, self.r)
            self.jump = (
                self.pos,
                approach(self.pos, goal, min(w, h) * 0.52 if climbing else self.size * 1.8),
            )
            self.progress = 0
            self.direction = self.face(target[0])


@dataclass
class Race:
    players: dict[str, Runner]
    start: float
    cross_screens: bool
    climbing: bool
    scores: dict[str, int] = field(default_factory=lambda: {"neuro": 0, "evil": 0})
    last_hit: float = -1e9
    touching: bool = False
    previous: Point | None = None
    previous_area: Area | None = None
    velocity: Point = (0, 0)
    finished: bool = False

    def remaining(self, now: float) -> int:
        return max(0, math.ceil(self.start + 20 - now))

    def advance(self, now: float, dt: float, cursor: Point, area: Area) -> None:
        if self.finished:
            return
        if self.remaining(now) == 0:
            self.finished = True
            self.previous = None
            self.velocity = (0, 0)
            return
        vx, vy = self.velocity
        if self.previous and area == self.previous_area and dt > 0:
            alpha = 1 - math.exp(-dt * 12)
            vx += (limit((cursor[0] - self.previous[0]) / dt, -1100, 1100) - vx) * alpha
            vy += (limit((cursor[1] - self.previous[1]) / dt, -1100, 1100) - vy) * alpha
        else:
            vx = vy = 0
        self.velocity = (vx, vy)
        self.previous, self.previous_area = cursor, area
        for who, p in self.players.items():
            if not p.jump and p.travel(area, dt, self.cross_screens, self.climbing):
                continue
            goal = cursor if who == "neuro" else (cursor[0] + vx * 0.18, cursor[1] + vy * 0.18)
            p.chase(goal, dt, self.climbing)
        self.make_room()
        contacts = []
        for who, p in self.players.items():
            dist = math.dist(cursor, p.pos)
            if not p.route and area == p.area and dist <= p.r:
                contacts.append((dist, self.scores[who], who))
        if contacts and not self.touching and now - self.last_hit >= 1:
            self.scores[min(contacts)[-1]] += 1
            self.last_hit = now
        self.touching = bool(contacts)

    def make_room(self) -> None:
        """Leave two visible silhouettes when both reach the same stretch of edge."""
        a, b = self.players.values()
        if a.area != b.area or a.jump or b.jump or a.route or b.route:
            return
        area = a.area
        r = max(a.r, b.r)
        if abs(a.pos[1] - b.pos[1]) < 1:
            axis = 0
            start, end = area.x + r, area.x + area.width - r
        elif abs(a.pos[0] - b.pos[0]) < 1:
            axis = 1
            start, end = area.y + r, area.floor(r)
        else:
            return
        gap = min(end - start, 1.64 * min(a.r, b.r))
        if gap <= 0 or abs(a.pos[axis] - b.pos[axis]) >= gap:
            return
        mid = limit((a.pos[axis] + b.pos[axis]) / 2, start + gap / 2, end - gap / 2)
        first, last = sorted((a, b), key=lambda p: p.pos[axis])
        for runner, offset in ((first, -gap / 2), (last, gap / 2)):
            x, y = runner.pos
            runner.pos = (mid + offset, y) if axis == 0 else (x, mid + offset)

    @property
    def winner(self) -> str:
        diff = self.scores["neuro"] - self.scores["evil"]
        return "neuro" if diff > 0 else "evil" if diff < 0 else ""


@dataclass
class Treat:
    players: dict[str, Runner]
    area: Area
    pos: Point
    start: float
    target: str = ""
    cross_screens: bool = True
    climbing: bool = True
    partner: bool = True
    phase: str = "waiting"
    velocity: Point = (0, 0)
    age: float = 0
    owner: str = ""
    shared: bool = False
    pickup: str = ""
    origin: Point = (0, 0)
    peak: Point = (0, 0)
    expired: bool = False
    jumping: set[str] = field(default_factory=set)

    @property
    def radius(self) -> float:
        return max(14, self.players["neuro"].size * 0.14)

    @property
    def visible(self) -> bool:
        return self.phase in ("waiting", "held", "flying", "resting", "passing")

    @property
    def finished(self) -> bool:
        return self.phase == "done"

    def hold(self, point: Point, area: Area) -> None:
        if not self.visible or self.phase == "passing":
            return
        self.area = area
        self.pos = area.limit(point, self.radius)
        if self.phase != "held":
            self.age = 0
        self.phase = "held"
        self.velocity = (0, 0)
        self.target = ""

    def release(self, velocity: Point) -> None:
        if self.phase != "held":
            return
        hands = [
            (math.dist(p.pos, self.pos), k)
            for k, p in self.players.items()
            if p.area == self.area and not p.route and math.dist(p.pos, self.pos) <= p.r * 1.25
        ]
        if hands:
            self.target = min(hands)[1]
        cap = self.radius * 52
        self.velocity = (limit(velocity[0], -cap, cap), limit(velocity[1], -cap, cap))
        self.phase, self.age = "flying", 0

    def _step_ball(self, dt: float) -> None:
        x, y = self.pos
        vx, vy = self.velocity
        vy += self.radius * 48 * dt
        nx, ny = self.area.limit((x + vx * dt, y + vy * dt), self.radius)
        if abs(nx - x - vx * dt) > 0.01:
            vx *= -0.42
        if ny >= self.area.floor(self.radius) and vy >= 0:
            vy, vx = -vy * 0.24, vx * 0.68
            if abs(vy) < self.radius * 3:
                self.phase = "resting"
                vy = vx = 0
        elif ny <= self.area.y + self.radius:
            vy = abs(vy) * 0.38
        self.velocity = (vx, vy)
        self.pos = (nx, ny)

    def _take(self, who: str, how: str, minds: dict[str, Mind]) -> None:
        self.phase, self.age, self.owner, self.pickup = "taking", 0, who, how
        p = self.players[who]
        companion = self.players[other(who)]
        self.shared = bool(
            self.partner
            and companion.area == p.area
            and not companion.route
            and random.random() < sharing_chance(who, minds)
        )
        self.origin = p.pos
        self.peak = p.area.limit(self.pos, p.r)
        p.direction = p.face(self.pos[0])
        self.jumping.clear()

    def _wait_for_food(self, dt: float, now: float, minds: dict[str, Mind]) -> None:
        if self.phase == "waiting" and self.target:
            p = self.players[self.target]
            t = min(1.0, self.age / 0.5)
            self.pos = self.area.limit((p.pos[0], p.pos[1] - p.size * 1.05 * (1 - t * t)), self.radius)
            p.act("reach", dt, index=min(5, int(self.age / 0.04)))
            if t == 1:
                self._take(self.target, "give", minds)
            return
        if self.phase == "flying":
            if self.target:
                self._take(self.target, "give", minds)
                return
            self._step_ball(dt)
        candidates = []
        for k, p in self.players.items():
            if self.target and k != self.target:
                continue
            if self.phase == "waiting":
                p.act("look", dt, p.face(self.pos[0]))
                continue
            if p.travel(self.area, dt, self.cross_screens, self.climbing):
                continue
            floor = self.area.floor(p.r)
            x, y = self.pos
            if k in self.jumping:
                p.pos = (p.pos[0], floor)
                self.jumping.discard(k)
            aim = x
            peer = self.players[other(k)]
            if self.phase == "held" and peer.area == p.area:
                sign = -1 if (p.pos[0], k) < (peer.pos[0], other(k)) else 1
                gap = p.r * 0.86
                middle = limit(x, self.area.x + p.r + gap, self.area.x + self.area.width - p.r - gap)
                aim = middle + sign * gap
            p.ground(aim, dt, p.size * (2.15 if k == "neuro" else 2.3))
            if self.phase == "held":
                close = abs(p.pos[0] - x) < p.r
                high = y < floor - p.r
                if close and high:
                    # An offered cookie remains in the user's hand until release.
                    elapsed = (now - self.start + (0 if k == "neuro" else 0.28)) % 1.35
                    lift = min(p.size * 0.64, floor - y) * max(0, math.sin(elapsed * math.pi / 0.64))
                    self.jumping.add(k)
                    p.pos = self.area.limit((p.pos[0], floor - lift), p.r)
                    p.act("beg", dt, index=min(15, int(elapsed / 0.04)) if elapsed < 0.64 else 0)
                elif close:
                    p.act("reach", dt, index=5)
                continue
            if self.phase == "flying" and self.age < 0.14:
                continue
            dx, dy = abs(x - p.pos[0]), p.pos[1] - y
            grounded = self.phase == "resting" or y >= floor
            if dx < p.r * 0.72 and (grounded or -0.5 * p.size <= dy <= p.size * 1.15):
                candidates.append((math.dist(self.pos, p.pos), k, "pickup" if grounded else "catch"))
        if candidates:
            _, who, how = min(candidates)
            self._take(who, how, minds)

    def _eat(self, dt: float) -> None:
        first = self.players[self.owner]
        second = self.players[other(self.owner)]
        if second.route:
            second.travel(self.area, dt, self.cross_screens, self.climbing)
        elif self.partner and first.area == second.area and self.phase != "passing":
            sign = -1 if second.pos[0] < first.pos[0] else 1
            aim = first.pos[0] + sign * first.size * 1.08
            if not first.area.x + second.r <= aim <= first.area.x + first.area.width - second.r:
                aim = first.pos[0] - sign * first.size * 1.08
            second.ground(aim, dt, second.size * 1.85)
            if second.pose == "idle":
                second.act(
                    "reach" if self.shared else "look",
                    dt,
                    second.face(first.pos[0]),
                    5 if self.shared else None,
                )
        elif self.phase != "passing":
            second.act("idle", dt)
        if self.phase == "taking":
            duration = {"give": 0.4, "pickup": 0.8, "catch": 0.8}[self.pickup]
            t = min(1, self.age / duration)
            x, y = self.origin
            height = max(0, y - self.peak[1]) if self.pickup == "catch" else 0
            floor = first.area.floor(first.r)
            first.pos = (x, y + (floor - y) * t - 4 * t * (1 - t) * height)
            first.act(self.pickup + "0", dt, index=min(int(duration / 0.04) - 1, int(self.age / 0.04)))
            if t == 1:
                self.phase, self.age = "eating", 0
        elif self.phase == "passing":
            t = min(1, self.age / 0.62)
            x, y = second.pos
            self.pos = self.area.limit(
                (
                    first.pos[0] * (1 - t) + x * t,
                    first.pos[1] * (1 - t) + y * t - 4 * t * (1 - t) * first.r,
                ),
                self.radius,
            )
            first.act("wave", dt, first.face(x))
            second.act("give2", dt, second.face(first.pos[0]), min(9, int(t * 10)))
            if t == 1:
                self.phase, self.age = "eating", 2.08
        elif self.phase == "eating":
            step = min(103, int(self.age / 0.04))
            bite = step // 26
            if self.shared and bite >= 2:
                # The second half is passed once, after exactly two bites.
                if self.pickup != "passed":
                    self.pickup = "passed"
                    self.phase, self.age = "passing", 0
                    self.pos = first.pos
                    return
                first.act("blush", dt, first.face(second.pos[0]))
                second.act("bite" + str(bite), dt, second.face(first.pos[0]), step % 26)
            else:
                first.act("bite" + str(bite), dt, index=step % 26)
            if self.age >= 4.16:
                self.phase, self.age = "satisfied", 0
        else:
            eater = second if self.shared else first
            eater.act("satisfied", dt, index=min(17, int(self.age / 0.04)))
            if self.age >= 0.72:
                self.phase = "done"

    def advance(self, now: float, dt: float, minds: dict[str, Mind]) -> None:
        if self.finished:
            return
        if not self.owner and now - self.start >= 60 and self.phase != "held":
            self.expired = True
            self.phase = "done"
            return
        self.age += dt
        if self.owner:
            self._eat(dt)
        else:
            self._wait_for_food(dt, now, minds)

    def reward(self, minds: dict[str, Mind]) -> None:
        if not self.finished or not self.owner:
            return
        for who, m in minds.items():
            if who != self.owner and not self.shared:
                continue
            m.energy = bound(m.energy + (6 if self.shared else 10))
            m.mood = bound(m.mood + 7)
            m.irritation = bound(m.irritation - 8)
            m.boredom = 0
            if self.shared:
                m.sister = bound(m.sister + 1.5)
