"""Motion on live supports. Paths store window-relative destinations, never native API objects."""

from __future__ import annotations

import math
import random
from dataclasses import dataclass, replace

from .behavior import Mind
from .ledges import Anchor, Ledge, resolve
from .motion import Area, Frame, Point, Track, cross, passage


class Trail(Track):
    def __init__(
        self, point: Point, size: int, area: Area, edges: list[Ledge], anchor: Anchor | None = None
    ):
        super().__init__(point, size / 160)
        self.size = size
        self.area = area
        self.edges = edges
        self.stops: dict[int, Anchor] = {}
        if anchor:
            self.stops[0] = anchor

    @property
    def anchor(self) -> Anchor | None:
        return self.stops.get(len(self.legs))

    def hold(self, pose: str, seconds: float, facing: int) -> None:
        at = self.anchor
        super().hold(pose, seconds, facing)
        if at:
            self.stops[len(self.legs)] = at

    def travel(
        self, target: Anchor | Point, pose: str = "jump", duration: float | None = None, direction: int = 0
    ) -> None:
        if isinstance(target, Anchor):
            edge = resolve(target, self.edges)
            assert edge is not None
            point = edge.point(target)
        else:
            point = target
        distance = math.dist(self.point, point)
        lift = 0
        if pose == "jump":
            lift = min(self.size * 0.85, max(self.size * 0.28, distance * 0.23))
            duration = duration or max(0.42, math.sqrt(distance / (self.size * 2.7)))
        self.go(point, pose, duration, direction, lift=lift)
        if isinstance(target, Anchor):
            self.stops[len(self.legs)] = target

    def descend(self) -> None:
        self.travel((self.point[0], self.area.floor(self.size / 2)), "fall")

    def meet(self, stage: Area, allow_cross: bool, climbing: bool) -> bool:
        if self.area == stage:
            return True
        r = self.size / 2
        gate = passage(self.area, stage, r) if allow_cross else None
        if (
            not gate
            or not climbing
            and (
                gate.axis
                or abs(gate.exit[1] - self.area.floor(r)) > 0.5
                or abs(gate.entry[1] - stage.floor(r)) > 0.5
            )
        ):
            return False
        self.descend()
        cross(self, gate, self.area, stage, r)
        self.area = stage
        return True

    def sample(self, time: float, edges: list[Ledge]) -> tuple[Frame, Anchor | None] | None:
        """Recheck both ends of a moving leg, including its final landing."""
        for i, leg in enumerate(self.legs):
            if time < leg.start + leg.duration or i == len(self.legs) - 1:
                break
        a, b = self.stops.get(i), self.stops.get(i + 1)
        source = resolve(a, edges) if a else None
        dest = resolve(b, edges) if b else None
        if (b and not dest) or (a and not source and leg.pose not in ("jump", "fall")):
            return None
        surface = dest or source
        if (
            leg.pose != "jump"
            and source
            and dest
            and a.side == b.side
            and a.handle == b.handle
            and source != dest
        ):
            return None
        if surface:
            leg = replace(
                leg,
                source=source.point(a) if source else leg.source,
                target=dest.point(b) if dest else leg.target,
            )
        frame = leg.frame(time)
        at = b if time >= leg.start + leg.duration else None
        if source and source == dest and leg.pose != "jump":
            at = source.nearest(frame.center)
        if surface:
            frame = replace(frame, center=surface.area.limit(frame.center, self.size / 2))
        return frame, at


def solo_delay(mind: Mind, low: int, high: int, eco: bool) -> float:
    mid = (low + high) / 2
    if mind.wants_care:
        low = mid
    elif mind.boredom > 35 or mind.mood >= 68:
        high = mid
    return random.uniform(low, high) * (2 if eco else 1)


def solo(t: Trail, who: str, m: Mind, partner: Point, previous: str, climbing: bool, jumps: bool) -> str:
    """Pick a feasible personal project. Idle choices are deliberately silent."""
    size = t.size
    area = t.area
    here = resolve(t.anchor, t.edges) if t.anchor else None
    options = []
    for edge in t.edges:
        if edge.area != area or (edge.side != "top" and not climbing):
            continue
        if here and edge != here and not jumps:
            continue
        # Reserve a resting place for the other sister.
        targets = [edge.at(v) for v in (edge.lo, (edge.lo + edge.hi) / 2, edge.hi)]
        targets = [a for a in targets if math.dist(edge.point(a), partner) >= size * 0.95]
        if targets:
            options.append((edge, targets))
    roofs = [(e, pts) for e, pts in options if e.side == "top"]
    walls = [(e, pts) for e, pts in options if not e.horizontal]
    undersides = [(e, pts) for e, pts in options if e.side == "bottom"]
    choices = {"roam": 2, "rest": 1 if not m.wants_care else 13}
    if roofs:
        choices["perch"] = 6 + (m.curiosity / 12 if who == "neuro" else 4)
        if here and any(e.handle != here.handle for e, _ in roofs) and jumps:
            choices["hop"] = 8 + m.boredom / 10
    if m.energy >= 30 and climbing:
        choices["perimeter"] = 2 if options else 7
        if walls:
            choices["wall"] = 4 if who == "neuro" else 7
        if undersides:
            choices["hang"] = 4 + m.curiosity / 20
    if previous in choices and m.energy >= 25:
        choices.pop(previous)
    kind = random.choices(list(choices), list(choices.values()))[0] if m.energy >= 20 else "rest"
    facing = 1 if partner[0] > t.point[0] else -1
    if kind == "rest":
        if here and here.side != "top":
            t.descend()
        t.hold("yawn", 2.85, facing)
        t.hold("drowsy", 2.2, facing)
        t.hold("asleep" if m.energy < 40 else "sprawl", random.uniform(4, 8), facing)
    elif kind in ("roam", "perimeter"):
        t.descend()
        r = size / 2
        left, right = area.x + r, area.x + area.width - r
        x = left if t.point[0] < (left + right) / 2 else right
        if kind == "roam":
            x = max((random.uniform(left, right) for _ in range(5)), key=lambda x: abs(x - partner[0]))
            t.go((x, area.floor(r)), "run")
            t.hold("look" if who == "neuro" else "wink", 1.3, facing)
        else:
            side = -1 if x == left else 1
            t.go((x, area.floor(r)), "dash")
            t.go((x, area.y + r), "wall", direction=side)
            t.go((x - side * min(right - left, size * 2), area.y + r), "ceiling")
            t.hold("ceiling_hold", 1.2, -side)
            t.descend()
    else:
        pool = {"wall": walls, "hang": undersides}.get(kind, roofs)
        if kind == "hop":
            pool = [(e, pts) for e, pts in pool if e.handle != here.handle]
        if who == "evil" and random.random() < 0.75:
            e, pts = min(pool, key=lambda p: min(p[0].point(a)[1] for a in p[1]))
        else:
            e, pts = random.choice(pool)
        start = min(pts, key=lambda a: math.dist(t.point, e.point(a)))
        if here != e:
            t.travel(start)
        end = max(pts, key=lambda a: math.dist(t.point, e.point(a)))
        x, y = e.point(end)
        if not e.horizontal:
            side = 1 if e.side == "left" else -1
            t.travel(end, "wall" if y < t.point[1] else "wall_down", direction=side)
            t.hold("wall_hold", random.uniform(2, 4), side)
        else:
            side = 1 if x > t.point[0] else -1
            t.travel(end, "ceiling" if e.side == "bottom" else "walk", direction=side)
            t.hold("ceiling_hold" if e.side == "bottom" else "dangle", random.uniform(3, 6), -side)
    return kind


# Order of the three reveal strips in the imported RpsAction.
ROUND = 3.3


def hand_index(elapsed: float, hand: int) -> int:
    if elapsed < 0.48:
        return 49 + int(elapsed / 0.08)
    if elapsed < 1.92:
        return 55 + int((elapsed - 0.48) / 0.04) % 12
    return 67 + 18 * hand + min(17, int((elapsed - 1.92) / 0.075))


def rounds() -> list[tuple[int, int, int, int]]:
    result = []
    n = e = 0
    for _ in range(5):
        a, b = random.randrange(3), random.randrange(3)
        if a != b:
            if (a + 1) % 3 == b:
                n += 1
            else:
                e += 1
        result.append((a, b, n, e))
        if max(n, e) == 2:
            break
    return result


@dataclass
class Outing:
    kind: str
    lead: str
    tracks: dict[str, Trail]
    start: float
    finish: float
    hands: list[tuple[int, int, int, int]]
    winner: str = ""

    @property
    def duration(self) -> float:
        return max(t.time for t in self.tracks.values())

    @property
    def cues(self) -> tuple[float, ...]:
        return (0, 1.3, self.start + 0.6, self.start + 2.6, self.finish, self.finish + 1)

    def gesture(self, who: str, elapsed: float, frame: Frame) -> Frame:
        if frame.pose != "rps":
            return frame
        t = max(0.0, elapsed - self.start)
        hand = self.hands[min(len(self.hands) - 1, int(t / ROUND))][int(who == "evil")]
        return replace(frame, index=hand_index(t % ROUND, hand))

    def scores(self, elapsed: float) -> tuple[int, int]:
        if not self.hands:
            return (
                (int(self.winner == "neuro"), int(self.winner == "evil"))
                if elapsed >= self.finish
                else (0, 0)
            )
        count = min(len(self.hands), max(0, 1 + math.floor((elapsed - self.start - 1.92) / ROUND)))
        return self.hands[count - 1][2:] if count else (0, 0)


def together(
    kind: str, lead: str, tracks: dict[str, Trail], stage: Area, climbing: bool, jumps: bool, crossing: bool
) -> Outing | None:
    """Plan a shared rendezvous, then align both performances on one clock."""
    size = tracks[lead].size
    if stage.width < size * 2 or stage.height < size:
        return None
    if not all(t.meet(stage, crossing, climbing) for t in tracks.values()):
        return None
    edges = [e for e in tracks[lead].edges if e.area == stage]
    tops = [e for e in edges if e.side == "top" and e.span >= size]
    wall = None
    if kind == "assist":
        if not climbing:
            return None
        pairs = [
            (e, w)
            for e in tops
            for w in edges
            if w.handle == e.handle
            and not w.horizontal
            and w.lo <= w.base + size * 0.51
            and abs((e.lo if w.side == "left" else e.hi) - w.fixed) <= size * 1.01
        ]
        if not pairs:
            return None
        roof, wall = random.choice(pairs)
    else:
        roof = min(
            tops,
            key=lambda e: math.dist(tracks[lead].point, e.point(e.nearest(tracks[lead].point))),
            default=None,
        )
    if not roof and kind not in ("nap", "rps"):
        return None
    second = None
    if kind == "parkour":
        if not jumps:
            return None
        second = next((e for e in tops if e.handle != roof.handle), None)
        if not second:
            return None
    left, right = sorted(tracks, key=lambda who: tracks[who].point[0])
    if wall:
        left = lead if wall.side == "right" else next(k for k in tracks if k != lead)
        right = next(k for k in tracks if k != left)
    order = [left, right]
    middle = (roof.lo + roof.hi) / 2 if roof else stage.x + stage.width / 2
    gap = min(size * 1.08, roof.span if roof else stage.width - size)
    for i, k in enumerate(order):
        t = tracks[k]
        direction = 1 - 2 * i
        if t.anchor and (not jumps and t.anchor.handle != (roof.handle if roof else None)):
            t.descend()
        if wall:
            if k == lead:
                t.travel(roof.at(roof.lo + size if direction > 0 else roof.hi - size))
            else:
                t.travel(wall.at(wall.hi))
        elif roof:
            x = middle - direction * gap / 2
            if kind == "tour":
                x = roof.lo if i == 0 else roof.hi
            t.travel(roof.at(x))
        else:
            t.descend()
            t.go((middle - direction * gap / 2, stage.floor(size / 2)), "run")
    start = max(2.4, max(t.time for t in tracks.values()))
    hands = rounds() if kind == "rps" else []
    finishes = {}
    winner = ""
    if hands:
        n, e = hands[-1][2:]
        winner = "neuro" if n > e else "evil" if e > n else ""
    for i, k in enumerate(order):
        t = tracks[k]
        direction = 1 - 2 * i
        t.hold("wall_hold" if wall and k != lead else "look", start - t.time, direction)
        if kind == "perch":
            t.hold("dangle", 9, direction)
        elif kind == "nap":
            t.hold("yawn", 2.8, direction)
            t.hold("drowsy", 2.2, direction)
            t.hold("asleep", 9, direction)
            t.hold("dangle" if roof else "sit", 1.2, direction)
        elif kind == "tour":
            t.hold("look", 1.6, direction)
            t.travel(roof.at(middle - direction * gap / 2), "walk", max(1.0, roof.span / (size * 2.2)))
            t.hold("wave" if k == lead else "wink", 2, direction)
            t.hold("dangle", 3, direction)
        elif kind == "assist":
            corner = roof.lo if wall.side == "left" else roof.hi
            high = wall.at(wall.lo)
            if k == lead:
                t.travel(roof.at(corner), "creep", 2.5, direction)
                t.hold("reach", 1.6, direction)
                t.travel(roof.at(corner - direction * size), "creep", 1.2, -direction)
                t.hold("reach", 0.9, direction)
            else:
                t.travel(high, "wall", 2.5, direction)
                t.hold("wall_hold", 2.5, direction)
                t.travel(roof.at(corner), "jump", 1.2, direction)
            t.hold("dangle", 3, direction)
        elif kind == "parkour":
            t.hold("idle", 1.1, direction)
            speed = random.uniform(0.85, 1.15)
            dest = second.at((second.lo + second.hi) / 2 - direction * size / 2)
            t.travel(dest, "jump", 1.45 * speed)
            t.hold("sit", 0.36, direction)
            t.travel(roof.at(middle - direction * gap / 2), "jump", 1.45 * speed)
            finishes[k] = t.time
        elif kind == "rps":
            t.hold("rps", len(hands) * ROUND, direction)
        else:
            raise ValueError(kind)
    finish = max(t.time for t in tracks.values())
    if finishes:
        winner = min(finishes, key=finishes.get)
    if finishes or hands:
        for i, k in enumerate(order):
            tracks[k].hold("dance" if k == winner else "sit" if winner else "wink", 5, 1 - 2 * i)
    return Outing(kind, lead, tracks, start, finish, hands, winner)
