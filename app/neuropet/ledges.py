"""Visible window edges in logical display coordinates. No window contents or titles."""

from __future__ import annotations

import math
from dataclasses import dataclass

from .motion import Area, Point


@dataclass(frozen=True)
class Window:
    handle: int
    left: int
    top: int
    right: int
    bottom: int
    usable: bool = True

    def bounds(self, area: Area) -> tuple[float, float, float, float]:
        x, y = area.origin
        s = area.scale
        return (
            area.x + (self.left - x) / s,
            area.y + (self.top - y) / s,
            area.x + (self.right - x) / s,
            area.y + (self.bottom - y) / s,
        )


@dataclass(frozen=True)
class Anchor:
    handle: int
    side: str
    offset: float  # physical pixels from the actual window corner, even across DPI boundaries


@dataclass(frozen=True)
class Ledge:
    area: Area
    handle: int
    side: str
    base: float
    fixed: float
    lo: float
    hi: float
    length: float
    seam: bool = False

    @property
    def horizontal(self) -> bool:
        return self.side in ("top", "bottom")

    @property
    def span(self) -> float:
        return self.hi - self.lo

    def at(self, value: float) -> Anchor:
        return Anchor(
            self.handle, self.side, (min(self.hi, max(self.lo, value)) - self.base) * self.area.scale
        )

    def point(self, a: Anchor) -> Point:
        pos = min(self.hi, max(self.lo, self.base + a.offset / self.area.scale))
        return (pos, self.fixed) if self.horizontal else (self.fixed, pos)

    def nearest(self, point: Point) -> Anchor:
        return self.at(point[0 if self.horizontal else 1])


def resolve(a: Anchor, edges: list[Ledge]) -> Ledge | None:
    """Follow moves and resize. Never slide across an occluded section."""
    for e in edges:
        if e.handle != a.handle or e.side != a.side:
            continue
        pos = e.base + a.offset / e.area.scale
        if e.lo - 0.01 <= pos <= e.hi + 0.01:
            return e
        # A shrinking far corner may push the pet back onto the remaining edge.
        if pos > e.hi and math.isclose(e.hi, e.base + e.length):
            return e
    return None


def _neighbours(area: Area, areas: list[Area]) -> list[tuple[float, float, float, float]]:
    """Project adjacent physical work areas into this screen's logical coordinates."""
    result = []
    for other in areas:
        if other == area:
            continue
        x = area.x + (other.origin[0] - area.origin[0]) / area.scale
        y = area.y + (other.origin[1] - area.origin[1]) / area.scale
        result.append(
            (x, y, x + other.width * other.scale / area.scale, y + other.height * other.scale / area.scale)
        )
    return result


def ledges(windows: list[Window], areas: list[Area], size: int, *, crossing: bool = False) -> list[Ledge]:
    """Front to back. Subtract occluders from the full footprint and contact line."""
    result = []
    r = size / 2
    for area in areas:
        front = []
        neighbours = _neighbours(area, areas) if crossing else []
        for window in windows:
            left, top, right, bottom = window.bounds(area)
            if not neighbours and (
                right <= area.x
                or left >= area.x + area.width
                or bottom <= area.y
                or top >= area.y + area.height
            ):
                continue
            if window.usable:
                for side, base, end, fixed, horizontal in (
                    ("top", left, right, top - r, True),
                    ("bottom", left, right, bottom + r, True),
                    ("left", top, bottom, left - r, False),
                    ("right", top, bottom, right + r, False),
                ):
                    x, y, w, h = (
                        (area.x, area.y, area.width, area.height)
                        if horizontal
                        else (area.y, area.x, area.height, area.width)
                    )
                    # A footprint may straddle a real shared boundary, never a gap.
                    low, high = x + r, x + w - r
                    fits = y + r <= fixed <= y + h - r
                    if not y <= fixed <= y + h:
                        continue
                    for a, c, d, f in neighbours:
                        if not horizontal:
                            a, c, d, f = c, a, f, d
                        if c <= fixed - r and f >= fixed + r:
                            if abs(d - x) < 0.8:
                                low = x
                            if abs(a - x - w) < 0.8:
                                high = x + w
                        if not fits and (
                            (fixed < y + r and abs(f - y) < 0.8)
                            or (fixed > y + h - r and abs(c - y - h) < 0.8)
                        ):
                            low, high = max(low, a + r), min(high, d - r)
                            fits = True
                    lo, hi = max(low, base + r), min(high, end - r)
                    if hi < lo or not fits:
                        continue
                    seam = lo < x + r or hi > x + w - r or not y + r <= fixed <= y + h - r
                    pieces = [(lo, hi)]
                    for a, c, d, f in front:
                        if not horizontal:
                            a, c, d, f = c, a, f, d
                        # Include the strip of the frame where fingers or dangling feet overlap.
                        inside = size * 0.15 if side == "top" else max(2, size * 0.065)
                        if c >= fixed + r + (inside if side in ("top", "left") else 0) or f <= fixed - r - (
                            inside if side in ("bottom", "right") else 0
                        ):
                            continue
                        parts = []
                        for start, stop in pieces:
                            if a - r >= stop or d + r <= start:
                                parts.append((start, stop))
                            else:
                                if a - r >= start:
                                    parts.append((start, a - r))
                                if d + r <= stop:
                                    parts.append((d + r, stop))
                        pieces = parts
                        if not pieces:
                            break
                    for start, stop in pieces:
                        result.append(
                            Ledge(area, window.handle, side, base, fixed, start, stop, end - base - r, seam)
                        )
            front.append((left, top, right, bottom))
            if (
                left <= area.x
                and top <= area.y
                and right >= area.x + area.width
                and bottom >= area.y + area.height
            ):
                break
    return result


def landing(
    point: Point,
    area: Area,
    edges: list[Ledge],
    size: int,
    occupied: Point | None,
    *,
    lost: int = 0,
    jumps: bool = True,
) -> Anchor | None:
    """Try another reachable roof first on loss of support. Otherwise fall vertically."""
    choices = []
    for edge in edges:
        if edge.area != area or edge.side != "top":
            continue
        a = edge.nearest(point)
        x, y = dest = edge.point(a)
        if occupied and math.dist(occupied, dest) < size * 0.9:
            continue
        distance = math.dist(point, dest)
        if lost and jumps and edge.handle != lost and distance <= size * 2 and y >= point[1] - size * 1.6:
            choices.append((0, distance, a))
        elif abs(x - point[0]) <= 1 and y >= point[1] - 1:
            choices.append((1, distance, a))
    return min(choices, key=lambda c: c[:2])[2] if choices else None


def make_room(edge: Ledge, a: Anchor, b: Anchor, size: int) -> tuple[Anchor, Anchor] | None:
    """Preserve the order of neighbours when a resize pushes them into one corner."""
    axis = 0 if edge.horizontal else 1
    x, y = edge.point(a)[axis], edge.point(b)[axis]
    if abs(x - y) >= size - 0.01:
        return a, b
    if edge.span < size:
        return None
    start = min(edge.hi - size, max(edge.lo, (x + y - size) / 2))
    pair = edge.at(start), edge.at(start + size)
    return pair if a.offset <= b.offset else pair[::-1]
