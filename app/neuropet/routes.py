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
        self.flights: dict[int, tuple[Point, Point]] = {}
        self.race = False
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

    def bridges(self, here: Ledge, goal: Ledge, limit: float) -> list[Ledge]:
        """Fewest intermediate visible roofs, without adding climbs to a walking route."""
        paths = {here: []}
        candidates = [
            e
            for e in self.edges
            if e.area == here.area and e.side == "top" and e.handle not in (here.handle, goal.handle)
        ]
        pending = [here]
        for edge in pending:
            for dest in (goal, *candidates):
                if dest in paths:
                    continue
                takeoff = edge.point(edge.nearest(dest.point(dest.at(dest.lo))))
                if math.dist(takeoff, dest.point(dest.nearest(takeoff))) > limit:
                    continue
                if dest == goal:
                    return paths[edge]
                paths[dest] = [*paths[edge], dest]
                pending.append(dest)
        return []

    def arrive(self, target: Anchor, *, race: bool = False, pace: float = 1.0, facing: int = 0) -> None:
        """Walk to the takeoff point. Only a vertical jump from the floor can exceed the range."""
        self.race |= race
        edge = resolve(target, self.edges)
        assert edge is not None
        dest = edge.point(target)
        limit = self.size * (3 if race else 2)
        here = resolve(self.anchor, self.edges) if self.anchor else None
        if here:
            approach = here.nearest(dest)
            if here != edge and math.dist(here.point(approach), dest) > limit:
                # The requested seat can be far beyond the nearest safe landing.
                near = edge.nearest(here.point(approach))
                if math.dist(here.point(approach), edge.point(near)) <= limit:
                    self.arrive(near, race=race, pace=pace, facing=facing)
                    self.arrive(target, race=race, pace=pace)
                    return
                bridges = self.bridges(here, edge, limit)
                if bridges:
                    for via in bridges:
                        self.arrive(via.nearest(self.point), race=race, pace=pace)
                    self.arrive(target, race=race, pace=pace, facing=facing)
                    return
            if here == edge or math.dist(here.point(approach), dest) <= limit:
                pt = here.point(approach)
                wall = not here.horizontal
                pose = (
                    ("wall" if pt[1] < self.point[1] else "wall_down")
                    if wall
                    else ("ceiling" if here.side == "bottom" else "dash" if race else "walk")
                )
                side = (1 if here.side == "left" else -1) if wall else 0
                self.travel(approach, pose, direction=side)
                if here == edge:
                    return
            else:
                self.descend()
                here = None
        floor = self.area.floor(self.size / 2)
        if not here and abs(self.point[1] - floor) > 0.5 and math.dist(self.point, dest) > limit:
            self.descend()
        if not here and abs(self.point[1] - floor) < 0.5:
            dx = dest[0] - self.point[0]
            max_dx = math.sqrt(max(0.0, limit**2 - (dest[1] - floor) ** 2))
            if abs(dx) > min(max_dx, self.size * 0.75):
                run = "dash" if abs(dx) > self.size * 2 or race else "run"
                self.go((dest[0], floor), run)
        launch = self.point
        direction = facing or (1 if dest[0] >= launch[0] else -1)
        distance = math.dist(launch, dest)
        self.hold(
            "sit" if not here or here.side == "top" else "ceiling_hold" if here.horizontal else "wall_hold",
            0.12,
            (1 if here.side == "left" else -1) if here and not here.horizontal else direction,
        )
        self.travel(target, "jump", max(0.38, math.sqrt(distance / (self.size * 2.7))) * pace, direction)
        self.hold(
            "sit" if edge.side == "top" else "ceiling_hold" if edge.horizontal else "wall_hold",
            0.14,
            (1 if edge.side == "left" else -1) if not edge.horizontal else direction,
        )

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
            lift = self.size * 0.27 + abs(point[1] - self.point[1]) * 0.32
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

    def retarget(self, time: float, current: Point, edges: list[Ledge]) -> float:
        """Replace an unsafe takeoff with a new approach from the last displayed position."""
        for i, leg in enumerate(self.legs):
            if leg.start + leg.duration > time:
                break
        if leg.pose != "jump" or not (target := self.stops.get(i + 1)):
            return 0.0
        edge = resolve(target, edges)
        if not edge or edge.area != self.area:
            return 0.0
        old = self.flights.get(i)
        dest = edge.point(target)
        launch = self.stops.get(i) if not old else None
        support = resolve(launch, edges) if launch else None
        if old:
            if math.dist(old[1], dest) <= self.size * 0.12:
                return 0.0
        else:
            origin = support.point(launch) if support else leg.source
            safe = math.dist(origin, dest) <= self.size * (3 if self.race else 2)
            vertical = (
                abs(origin[0] - dest[0]) < 0.5 and abs(origin[1] - self.area.floor(self.size / 2)) < 0.5
            )
            if (safe or vertical) and (not launch or support):
                return 0.0
        # Keep the remaining choreography and its relative anchors, delaying it by the detour.
        fresh = Trail(
            current, self.size, self.area, edges, launch if launch and resolve(launch, edges) else None
        )
        if old or (launch and not support):
            fresh.descend()
        fresh.arrive(target, race=self.race)
        if fresh.time < 0.001:
            fresh.hold("sit", 0.15, leg.direction)
        shift = max(0.0, time + fresh.time - leg.start - leg.duration)
        fresh.hold("sit", leg.start + leg.duration + shift - time - fresh.time, leg.direction)
        self.legs = [replace(item, start=item.start + time) for item in fresh.legs] + [
            replace(item, start=item.start + shift) for item in self.legs[i + 1 :]
        ]
        self.stops = {
            **fresh.stops,
            **{j - i - 1 + len(fresh.legs): a for j, a in self.stops.items() if j > i},
        }
        self.flights.clear()
        self.time += shift
        self.edges = edges
        return shift

    def wait_at(self, when: float, seconds: float) -> None:
        """Wait on the current ledge before the first synchronised gesture."""
        for i, leg in enumerate(self.legs):
            if leg.start >= when - 0.00001:
                break
        else:
            return
        from .motion import Leg

        self.legs[i:] = [Leg(when, seconds, leg.source, leg.source, "idle", leg.direction)] + [
            replace(item, start=item.start + seconds) for item in self.legs[i:]
        ]
        self.stops = {j + int(j > i): a for j, a in self.stops.items()}
        if i in self.stops:
            self.stops[i + 1] = self.stops[i]
        self.time += seconds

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
            # Adjacent screens may use different Qt origins and scales. Interpolate the
            # physical offset only when the two visible portions actually meet.
            left, right = sorted((source, dest), key=lambda e: e.at(e.lo).offset)
            if (
                left.area == right.area
                or not left.seam
                or not right.seam
                or abs(left.at(left.hi).offset - right.at(right.lo).offset) > 1
            ):
                return None
            local = replace(leg, source=(a.offset, 0), target=(b.offset, 0)).frame(time)
            at = replace(a, offset=local.center[0])
            on = resolve(at, edges)
            if not on:
                return None
            return replace(local, center=on.point(at)), at
        if surface:
            leg = replace(
                leg,
                source=source.point(a) if source else leg.source,
                target=dest.point(b) if dest else leg.target,
            )
        if leg.pose == "jump":
            if dest and dest.area != self.area:
                return None
            # Never drag a pet through the air when the window moves after takeoff.
            origin, goal = self.flights.setdefault(i, (leg.source, leg.target))
            if math.dist(goal, leg.target) > self.size * 0.12:
                return None
            leg = replace(leg, source=origin, target=goal)
        frame = leg.frame(time)
        at = b if time >= leg.start + leg.duration else None
        if source and source == dest and leg.pose != "jump":
            at = source.nearest(frame.center)
        if surface and not at:
            frame = replace(
                frame, center=surface.area.limit(frame.center, 0 if surface.seam else self.size / 2)
            )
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
            t.arrive(start)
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

    def reroute(self, elapsed: float, positions: dict[str, Point], edges: list[Ledge]) -> None:
        shifts = {k: t.retarget(elapsed, positions[k], edges) for k, t in self.tracks.items()}
        delay = max(shifts.values())
        if not delay:
            return
        if elapsed < self.start:
            for k, t in self.tracks.items():
                if delay > shifts[k]:
                    t.wait_at(self.start, delay - shifts[k])
            self.start += delay
        self.finish += delay
        if self.kind == "parkour":
            arrivals = {k: t.legs[-1].start for k, t in self.tracks.items()}
            self.finish = max(arrivals.values())
            self.winner = min(arrivals, key=arrivals.get)
            for k, t in self.tracks.items():
                t.legs[-1] = replace(t.legs[-1], pose="dance" if k == self.winner else "sit")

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
                t.arrive(roof.at(roof.lo + size if direction > 0 else roof.hi - size))
            else:
                t.arrive(wall.at(wall.hi))
        elif roof:
            x = middle - direction * gap / 2
            if kind == "tour":
                x = roof.lo if i == 0 else roof.hi
            t.arrive(roof.at(x))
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
            t.arrive(dest, race=True, pace=speed)
            t.hold("sit", 0.36, direction)
            t.arrive(roof.at(middle - direction * gap / 2), race=True, pace=speed)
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
