"""Transparent per-pet windows, bounded motion and asset-independent test figures."""

from __future__ import annotations

import math
import random
import sys
import time
from functools import lru_cache

from PySide6.QtCore import QPoint, QPointF, QRect, QRectF, Qt, Signal
from PySide6.QtGui import (
    QBrush,
    QColor,
    QGuiApplication,
    QImage,
    QLinearGradient,
    QPainter,
    QPen,
    QPixmap,
    QRegion,
)
from PySide6.QtWidgets import QLabel, QWidget

from .assets import Pack, Pose
from .behavior import Mind
from .interaction import Stroke
from .media import wayland
from .motion import Area, Frame
from .state import NAMES

ACCENT = {"neuro": "#0d8078", "evil": "#9d54a8"}
PALE = {"neuro": "#D9F6EE", "evil": "#F3E4F7"}
INK = "#233049"


def robot(
    who: str,
    phase: float = 0,
    mode: str = "idle",
    level: float = 0,
    emotion: str = "neutral",
    index: int | None = None,
) -> QPixmap:
    """Two little wind-up devices with a moving antenna and independent feet."""
    pm = QPixmap(128, 128)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    left = who == "neuro"
    bright = "#54E8CB" if left else "#E89AF5"
    swing = math.sin(phase)
    step = (
        math.sin(phase * (6 if mode in ("run", "dash") else 3.1))
        if mode in ("walk", "run", "dash", "dance", "wall", "wall_down", "ceiling")
        else 0
    )
    if mode == "dangle":
        step = math.sin(phase * 2)
    if mode.startswith("ceiling"):
        p.translate(128, 128)
        p.rotate(180)
    if mode.startswith("wall"):
        p.translate(64, 64)
        p.rotate(90)
        p.translate(-64, -64)
    p.translate(64, 83)
    if mode == "dance":
        p.rotate(14 * math.sin(phase * 2))
    elif mode == "drag":
        p.rotate(10 * swing)
    elif mode == "jump":
        p.rotate(12 * math.sin(phase * 2))
    elif mode in ("sleep", "asleep", "drowsy", "sprawl"):
        p.rotate(-10)
    p.translate(-64, -83)

    def frame(color=INK, width=3.0):
        p.setPen(
            QPen(
                QColor(color),
                width,
                Qt.PenStyle.SolidLine,
                Qt.PenCapStyle.RoundCap,
                Qt.PenJoinStyle.RoundJoin,
            )
        )

    def box(x, y, w, h, r, c):
        p.setBrush(QBrush(c if isinstance(c, QLinearGradient) else QColor(c)))
        p.drawRoundedRect(QRectF(x, y, w, h), r, r)

    def circle(x, y, r, c):
        p.setBrush(QColor(c))
        p.drawEllipse(QPointF(x, y), r, r)

    frame()
    for sign in (-1, 1):
        up = max(0, sign * step) * 10
        box(52 + sign * 16 + sign * step * 7, 108 - up, 24, 14, 7, INK)
        box(52 + sign * 16 + sign * step * 7, 106 - up, 24, 12, 6, bright)
    p.translate(0, 2 * swing - 3 * abs(step) + (6 if mode in ("sit", "sleep") else 0))
    box(37, 76, 54, 32, 14, "#FFF9EE")
    box(47, 83, 34, 16, 6, INK)
    p.setPen(Qt.PenStyle.NoPen)
    for i in range(3):
        box(52 + 9 * i, 88, 5, 6, 2, bright if i < 2 or level > 0.2 else "#677487")
    frame()
    for sign in (-1, 1):
        raise_hand = (
            (mode == "wave" and sign == 1)
            or mode in ("dance", "hug", "beg", "reach")
            or mode.startswith(("give", "catch", "pickup"))
        )
        arm = QPointF(
            64 + sign * (43 + 3 * swing), 94 - abs(step) * 7 if not raise_hand else 54 + 12 * swing
        )
        frame(INK, 7)
        p.drawLine(QPointF(64 + sign * 19, 87), arm)
        frame()
        circle(arm.x(), arm.y(), 8, bright)
    if mode in ("pat_high", "blush", "sit_blush") and index is not None:
        p.translate((index // 3 - 4) * 1.6, index % 3 * 3)
    p.translate(0, 1.8 * swing)
    frame(INK, 4)
    p.drawLine(QPointF(64, 34), QPointF(66 + 7 * swing, 13))
    frame()
    circle(66 + 7 * swing, 13, 7, "#ffb854" if not left else "#ff8c67")
    box(9, 43, 110, 28, 10, bright)
    shell = QLinearGradient(0, 25, 0, 85)
    shell.setColorAt(0, QColor("#FFFFFF"))
    shell.setColorAt(1, QColor("#AEDFD9" if left else "#D5B6E9"))
    box(16, 25, 96, 60, 24 if left else 16, shell)
    box(23, 32, 82, 45, 19 if left else 12, INK)
    blink = mode in ("sleep", "asleep", "drowsy") or phase % (math.pi * 4) > 12.13
    for i, x in enumerate((45, 83)):
        frame(bright, 4)
        y = 46 if mode in ("look", "reach", "beg") else 51 if emotion != "surprised" else 47
        if blink or (mode == "wink" and i == 0):
            p.drawLine(x - 6, 53, x + 6, 53)
        elif emotion == "happy" or mode in ("blush", "pat_high", "sit_blush", "hug"):
            p.drawArc(QRectF(x - 6, 48, 12, 12), 0, 180 * 16)
        else:
            box(x - 2, y - 6, 5, 11, 2, bright)
            if emotion == "annoyed" or not left:
                p.drawLine(x - 7, 39 + 6 * i, x + 7, 45 - 6 * i)
        frame("#FF9A99", 2.4)
        p.drawLine(x - 6, 64, x + 2, 64)
    frame("#FFFFFF", 2)
    if mode == "yawn":
        circle(64, 62, 5 + 2 * swing, "#FF8F92")
    elif level > 0.06:
        box(59, 56, 10, 3 + level * 9, 4, "#FF8F92")
    elif emotion == "annoyed":
        p.drawLine(60, 62, 68, 62)
    else:
        p.drawArc(QRectF(58, 54, 12, 10), 190 * 16, 160 * 16)
    if mode == "rps" and index is not None:
        p.translate(0, 7 * math.sin(phase * 6) if index < 67 else 0)
        frame(INK, 3)
        circle(27, 86, 19, bright)
        frame(INK, 4)
        if index >= 103:
            box(19, 75, 16, 22, 2, "#FFFFFF")
        elif index >= 85:
            p.drawLine(20, 77, 34, 95)
            p.drawLine(34, 77, 20, 95)
        elif index >= 67:
            circle(27, 86, 8, INK)
        else:
            p.drawArc(QRectF(20, 79, 14, 14), 0, 270 * 16)
    if mode.startswith("bite"):
        r = 16 - int(mode[-1]) * 3
        frame("#905527", 2)
        circle(64, 85 + 4 * swing, r, "#FFCC76")
        for dx, dy in ((-0.4, -0.3), (0.4, -0.3), (0, 0.35)):
            circle(64 + r * dx, 85 + 4 * swing + r * dy, 1.3, "#815029")
    p.end()
    return pm


@lru_cache(maxsize=96)
def png(path, flip):
    pm = QPixmap(str(path))
    if flip and not pm.isNull():
        pm = QPixmap.fromImage(pm.toImage().mirrored(True, False))
    return pm


@lru_cache(maxsize=1024)
def contact(pose: Pose, right: bool, size: int, side: str) -> int:
    """Distance from the PNG edge to a solid line of contact, ignoring isolated alpha flecks."""
    pm = png(pose.right if right and pose.right else pose.image, right and not pose.right)
    if pm.isNull():
        return 0
    im = (
        pm.toImage()
        .scaled(size, size, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
        .convertToFormat(QImage.Format.Format_RGBA8888)
    )
    width, height = im.width(), im.height()
    alpha = bytes(im.constBits())[3::4]
    threshold = max(3, round(size * 0.04))
    for index in range(width if side == "wall" else height):
        if side == "wall":
            row = alpha[(width - 1 - index if right else index) :: width]
        else:
            y = index if side == "ceiling" else height - 1 - index
            row = alpha[y * width : (y + 1) * width]
        if sum(a > 160 for a in row) >= threshold:
            return index
    return 0


def workarea(pos: QPoint, areas: list[QRect]) -> QRect:
    def dist(a):
        return (
            max(a.left() - pos.x(), 0, pos.x() - a.right()) ** 2
            + max(a.top() - pos.y(), 0, pos.y() - a.bottom()) ** 2
        )

    return min(areas, key=dist)


def fit(x, y, w, h, area: QRect):
    return QPoint(
        round(max(area.left(), min(x, area.right() + 1 - w))),
        round(max(area.top(), min(y, area.bottom() + 1 - h))),
    )


def desktop_areas() -> list[Area]:
    result = []
    for screen in QGuiApplication.screens():
        full, work = screen.geometry(), screen.availableGeometry()
        # Windows keeps display origins physical when Qt scales the local rectangle.
        scale = screen.devicePixelRatio() if sys.platform == "win32" else 1.0
        origin = (full.x() + (work.x() - full.x()) * scale, full.y() + (work.y() - full.y()) * scale)
        result.append(Area(*work.getRect(), scale, origin))
    return result


FALLBACKS = {
    "dangle": ("sit",),
    "drowsy": ("sit",),
    "asleep": ("sleep",),
    "yawn": ("look", "sit"),
    "sprawl": ("sit",),
    "creep": ("walk",),
    "rps": ("wave",),
    "look": ("sit",),
    "pat_high": ("blush", "wink"),
    "reach": ("wave", "look"),
    "beg": ("reach", "wave"),
    "satisfied": ("blush", "wink"),
    "dash": ("run", "walk"),
    "run": ("walk",),
    "walk": ("run",),
    "wall_down": ("wall", "walk"),
    "wall": ("walk",),
    "wall_hold": ("wall", "sit"),
    "ceiling_hold": ("ceiling", "sit"),
    "ceiling": ("walk",),
    "dance": ("wave", "wink"),
    "listen": ("sit",),
    "blush": ("wink",),
    "sit_blush": ("sit",),
    "jump": ("fall",),
    "hug": ("sit_blush", "sit"),
}


class Bubble(QLabel):
    def __init__(self):
        super().__init__(
            None,
            Qt.WindowType.ToolTip
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowTransparentForInput,
        )
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setWordWrap(True)
        self.setStyleSheet(
            "background:#fffdfa;color:#233049;border:1px solid #D9D8EE;border-radius:12px;padding:10px;font-size:15px;"
        )
        self.setMaximumWidth(360)


class Pet(QWidget):
    interact = Signal(str, str)
    held = Signal()
    menu = Signal(object)
    moved = Signal()

    def __init__(self, who: str):
        flags = (
            Qt.WindowType.Tool
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.WindowDoesNotAcceptFocus
        )
        super().__init__(None, Qt.WindowType.Window if wayland() else flags)
        self.who = who
        self.setWindowTitle(NAMES[who])
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setMouseTracking(True)
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.customContextMenuRequested.connect(lambda p: self.menu.emit(self.mapToGlobal(p)))
        self.bubble = Bubble()
        self.pin = None
        self.stroke = Stroke()
        self.pose_index: int | None = None
        self.contact_offset = QPoint()
        self.pat_pose = "blush"
        self.hand = QPoint()
        self.drag = False
        self.speaking = False
        self.covered = False
        self.level = 0.0
        self.velocity = 0.0
        self.direction = 1 if who == "neuro" else -1
        self.mode = "idle"
        self.emotion = "neutral"
        self.until = time.monotonic() + random.uniform(4, 10)
        self.start = time.monotonic()
        self.last = 0.0
        self.last_frame = None
        self.distance = 0.0
        self.pending_pat = False
        self.art = QPixmap()
        self.sheet = {}
        self.resize(128, 128)

    def configure(self, cfg, pack: Pack, restore=False):
        self.sheet = pack.sprites[self.who]
        self.scale = cfg.scale / 100
        self.size_px = round((184 if self.sheet.get("idle") else 128) * self.scale)
        self.resize(self.size_px, self.size_px)
        if restore:
            area = QGuiApplication.primaryScreen().availableGeometry()
            saved = cfg.positions.get(self.who)
            x = (
                area.center().x()
                + (-1 if self.who == "neuro" else 1) * (self.width() // 2 + 34)
                - self.width() // 2
            )
            pt = QPoint(x, area.bottom() - self.height() + 1)
            if (
                isinstance(saved, list)
                and len(saved) == 2
                and all(type(v) is int and abs(v) < 100000 for v in saved)
            ):
                pt = QPoint(*saved)
            self.move(pt)
        self.recover()
        self.render_frame(time.monotonic())

    def area(self):
        return workarea(
            self.geometry().center(), [s.availableGeometry() for s in QGuiApplication.screens()]
        )

    def recover(self):
        self.move(fit(self.x(), self.y(), self.width(), self.height(), self.area()))
        self.position_bubble()

    def action(self, mode, seconds=2.2, emotion="neutral"):
        if self.drag:
            return
        self.mode = mode
        self.pose_index = 12 if mode in ("blush", "sit_blush", "pat_high") else None
        self.start = time.monotonic()
        self.until = self.start + seconds
        self.emotion = emotion
        if mode == "jump":
            self.velocity = -405.0

    def face(self, partner: Pet):
        if self.drag or self.mode == "sleep" or self.area() != partner.area():
            return
        dx = partner.geometry().center().x() - self.geometry().center().x()
        if abs(dx) > 10:
            self.direction = 1 if dx > 0 else -1

    def listen(self, partner: Pet, seconds: float, mind: Mind):
        if self.drag or self.speaking or self.mode in ("jump", "sleep"):
            return
        self.face(partner)
        mood = "annoyed" if mind.irritation >= 35 else "happy" if mind.mood >= 68 else "curious"
        self.action("sit" if self.mode == "sit" or mind.wants_care else "idle", seconds, mood)

    def say(self, text):
        self.speaking = True
        self.bubble.setText(text)
        self.bubble.adjustSize()
        self.position_bubble()
        if self.isVisible() or self.covered:
            self.bubble.show()

    def follow(self, frame: Frame, now: float, *, joined: bool = False, covered: bool = False):
        if self.drag:
            return
        self.velocity = self.distance = 0.0
        self.mode = frame.pose
        self.pose_index = frame.index
        self.emotion = "happy" if self.mode in ("wink", "blush", "dance", "hug") else "curious"
        self.direction = frame.direction
        self.start = now - frame.elapsed
        self.until = now + 0.2
        if self.covered != covered:
            self.covered = covered
            self.setVisible(not covered)
        w = round(self.size_px * 1.6) if joined else self.size_px
        h = round(self.size_px * 1.1) if joined else self.size_px
        if (w, h) != (self.width(), self.height()):
            self.resize(w, h)
        x, y = frame.center
        if frame.pose == "dangle":
            y += self.foot_drop()
        self.contact_offset = QPoint()
        if not joined and not covered:
            pose = self.pose(self.mode, frame.elapsed)
            if pose:
                right = self.direction > 0
                if self.mode.startswith("wall"):
                    self.contact_offset.setX(self.direction * contact(pose, right, w, "wall"))
                elif self.mode.startswith("ceiling"):
                    self.contact_offset.setY(-contact(pose, right, w, "ceiling"))
                elif self.mode in (
                    "sit",
                    "idle",
                    "walk",
                    "run",
                    "dash",
                    "creep",
                    "asleep",
                    "drowsy",
                    "sprawl",
                ):
                    self.contact_offset.setY(contact(pose, right, w, "feet"))
        self.move(QPoint(round(x - w / 2), round(y + self.size_px / 2 - h)) + self.contact_offset)
        if joined:
            self.recover()
        if not covered:
            self.render_frame(now)
        if self.speaking:
            self.position_bubble()

    def foot_drop(self) -> int:
        if self.mode != "dangle":
            return 0
        poses = self.sheet.get("dangle")
        if poses and poses[0].anchor:
            pm = png(poses[0].image, False)
            if not pm.isNull():
                return round(
                    (pm.height() - poses[0].anchor[1]) * self.size_px / max(pm.width(), pm.height())
                )
        return round(self.size_px * 19 / 128)

    def release_scene(self):
        if self.covered:
            self.covered = False
            self.show()
        if self.foot_drop() or not self.contact_offset.isNull():
            self.move(self.pos() - self.contact_offset - QPoint(0, self.foot_drop()))
            self.contact_offset = QPoint()
        if self.width() != self.size_px:
            center = self.geometry().center().x()
            bottom = self.geometry().bottom()
            self.resize(self.size_px, self.size_px)
            self.move(center - self.width() // 2, bottom + 1 - self.height())
        self.velocity = self.distance = 0.0
        self.action("idle", 1.3)
        self.recover()
        self.render_frame(time.monotonic())

    def position_bubble(self):
        area = self.area()
        w = self.bubble.width()
        h = self.bubble.height()
        y = self.y() - h - 6
        if y < area.top():
            y = self.y() + self.height() + 5
        self.bubble.move(fit(self.x() + (self.width() - w) // 2, y, w, h, area))

    def silent(self):
        self.speaking = False
        self.level = 0
        self.bubble.hide()
        self.bubble.clear()

    def tick(self, now, dt, mind: Mind, partner: Pet | None = None, paused: bool = False):
        if not self.isVisible():
            return
        if self.pin is not None:
            if self.pending_pat and self.strokes:
                self.mode = self.pat_pose
                self.emotion = "happy"
                self.pose_index = self.stroke.sample(self.hand.x(), self.width(), self.direction > 0, now)
            self.render_frame(now)
            return
        if not self.drag:
            if self.mode in ("pat_high", "blush", "sit_blush") and self.pose_index is not None:
                self.pose_index = self.stroke.sample(
                    self.width() / 2, self.width(), self.direction > 0, now
                )
            if not paused and now > self.until and not self.speaking:
                self.action(*mind.rest_action())
            if not wayland() and not paused:
                a = self.area()
                floor = a.bottom() - self.height() + 1
                if self.y() < floor or self.velocity < 0:
                    self.velocity += 1100 * dt
                    y = self.y() + self.velocity * dt
                    if y >= floor:
                        self.velocity = 0
                        y = floor
                    self.move(self.x(), max(a.top(), round(y)))
                if self.mode == "walk" and not self.speaking:
                    self.distance += dt * 68 * self.scale
                    amount = int(self.distance)
                    self.distance -= amount
                    x = self.x() + self.direction * amount
                    if x < a.left() or x + self.width() > a.right() + 1:
                        self.direction *= -1
                    elif partner and self.approaching(partner, x):
                        self.action("idle", random.uniform(1, 3), "curious")
                        self.face(partner)
                        self.direction *= -1
                    else:
                        self.move(x, self.y())
        if self.speaking:
            self.position_bubble()
        self.render_frame(now)

    def approaching(self, partner: Pet, x: int) -> bool:
        if not partner.isVisible() or partner.drag or self.area() != partner.area():
            return False
        centre = self.geometry().center()
        delta = partner.geometry().center() - centre
        gap = abs(delta.x() - (x - self.x()))
        return (
            abs(delta.y()) < min(self.height(), partner.height()) * 0.6
            and gap < abs(delta.x())
            and gap < (self.width() + partner.width()) * 0.38
        )

    def pose(self, mode: str, elapsed: float) -> Pose | None:
        if self.pose_index is not None and self.sheet.get(mode):
            seq = self.sheet[mode]
            return seq[max(0, min(self.pose_index, len(seq) - 1))]
        if mode.startswith(("bite", "give", "catch", "pickup")) and mode not in self.sheet:
            mode = "sit" if mode.startswith("bite") else "wave"
        poses = next(
            (self.sheet[k] for k in (mode, *FALLBACKS.get(mode, ()), "idle") if self.sheet.get(k)), None
        )
        if poses:
            at = (elapsed * 1000) % sum(p.ms for p in poses)
            for pose in poses:
                at -= pose.ms
                if at < 0:
                    return pose
        return None

    def render_frame(self, now):
        mode = "drag" if self.drag else "fall" if self.velocity > 80 else self.mode
        pose = self.pose(mode, now - self.start)
        key = (pose, self.direction, self.width(), int(self.level * 8), self.emotion, mode)
        if pose and key == self.last_frame:
            return
        self.last_frame = key
        frame = QPixmap(self.size())
        frame.fill(Qt.GlobalColor.transparent)
        p = QPainter(frame)
        pm = QPixmap()
        if pose:
            right = self.direction > 0
            pm = png(pose.right if right and pose.right else pose.image, right and not pose.right)
        if pm.isNull():
            pm = robot(self.who, now * 2.7, mode, self.level, self.emotion, self.pose_index)
            if self.direction > 0:
                pm = QPixmap.fromImage(pm.toImage().mirrored(True, False))
            p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            p.drawPixmap(self.rect(), pm)
        else:
            w = self.width()
            ratio = min(w / pm.width(), self.height() / pm.height())
            if mode == "hug":
                ratio = min(ratio, self.size_px / 128)
            cx, cy = pose.anchor or (pm.width() / 2, pm.height())
            if right:
                cx = pm.width() - cx
            pt = fit(
                w / 2 - cx * ratio,
                self.height() - cy * ratio,
                round(pm.width() * ratio),
                round(pm.height() * ratio),
                self.rect(),
            )
            h = round(pm.height() * ratio)
            lift = round(self.level * min(4, h * 0.03))
            if mode.startswith(("ceiling", "wall")):
                if mode.startswith("ceiling"):
                    pt.setY(0)
                else:
                    pt.setX(w - round(pm.width() * ratio) if right else 0)
                lift = 0
            elif mode in (
                "sit",
                "idle",
                "walk",
                "run",
                "dash",
                "creep",
                "asleep",
                "drowsy",
                "sprawl",
                "dangle",
            ):
                pt.setY(self.height() - h)
                lift = 0
            p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            p.drawPixmap(QRect(pt.x(), pt.y() - lift, round(pm.width() * ratio), h), pm)
        p.end()
        self.art = frame
        if not wayland():
            self.setMask(QRegion(frame.mask()))
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.drawPixmap(0, 0, self.art)
        p.end()

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.held.emit()
            self.last_press = event.globalPosition().toPoint()
            self.pin = self.last_press - self.pos()
            self.hand = self.pin
            self.stroke = Stroke()
            self.pat_pose = (
                "sit_blush"
                if self.mode in ("sit", "look", "sit_blush")
                else ("pat_high" if self.pin.y() < self.height() * 0.24 else "blush")
            )
            self.pending_pat = self.pin.y() < self.height() * 0.5
            self.strokes = 0
            self.setCursor(Qt.CursorShape.ClosedHandCursor)

    def mouseMoveEvent(self, event):
        if self.pin is None:
            return
        point = event.globalPosition().toPoint()
        self.hand = point - self.pos()
        diff = point - self.last_press
        if (
            self.pending_pat
            and abs(self.hand.y() - self.pin.y()) < self.height() * 0.2
            and -0.06 * self.width() <= self.hand.x() <= self.width() * 1.06
        ):
            if abs(diff.x()) > max(4, self.width() * 0.045):
                self.strokes += 1
                self.last_press = point
            return
        if diff.manhattanLength() < 6 and not self.drag:
            return
        self.drag = True
        self.contact_offset = QPoint()
        self.pending_pat = False
        self.pose_index = None
        self.move(point - self.pin)
        self.position_bubble()

    def mouseReleaseEvent(self, event):
        if self.pin is None or event.button() != Qt.MouseButton.LeftButton:
            return
        self.pin = None
        self.last_press = self.hand = QPoint()
        self.stroke.last_x = self.width() / 2
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        if self.drag:
            self.drag = False
            self.velocity = 0
            self.recover()
            self.action("idle")
            self.moved.emit()
            self.interact.emit(self.who, "drag")
        elif self.pending_pat and self.strokes:
            self.action("sit_blush" if self.pat_pose == "sit_blush" else "blush", 1.1, "happy")
            self.interact.emit(self.who, "pet")
        else:
            self.interact.emit(self.who, "open")

    def closeEvent(self, event):
        self.bubble.hide()
        event.ignore()
        self.hide()
        self.interact.emit(self.who, "open")
