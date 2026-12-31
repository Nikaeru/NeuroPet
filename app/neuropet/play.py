"""Qt adapter for proximity, short social reactions and the two interactive games."""

from __future__ import annotations

import math
import time
from typing import TYPE_CHECKING

from PySide6.QtCore import QPoint, QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QCursor, QFont, QGuiApplication, QPainter, QPen, QRegion
from PySide6.QtWidgets import QLabel, QWidget

from .desktop import desktop_areas, fit
from .dialogue import other
from .interaction import Attention, Race, Runner, Treat
from .media import wayland
from .motion import Area, Point
from .replies import LABELS, exchange, joins_in, reaction_kind, score_lines
from .state import NAMES

if TYPE_CHECKING:
    from .controller import DesktopApp


def cursor_position() -> Point | None:
    if wayland() or QGuiApplication.platformName() in ("offscreen", "minimal"):
        return None
    point = QCursor.pos()
    return point.x(), point.y()


def area_at(point: Point, areas: list[Area]) -> Area:
    return min(areas, key=lambda a: math.dist(point, a.limit(point, 0)))


def center(widget: QWidget) -> Point:
    return widget.x() + widget.width() / 2, widget.y() + widget.height() / 2


class Biscuit(QWidget):
    """Only this small circular window accepts input. No desktop-wide mouse capture."""

    def __init__(self, game: Treat, areas: list[Area]):
        super().__init__(
            None,
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.WindowDoesNotAcceptFocus,
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.game = game
        self.areas = areas
        self.pin: QPoint | None = None
        self.velocity: Point = (0, 0)
        self.last = 0.0
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        size = round(game.radius * 2)
        self.setFixedSize(size, size)
        self.setMask(QRegion(self.rect(), QRegion.RegionType.Ellipse))
        self.setAccessibleName("Печенье")
        self.setToolTip("Перетащите в руки сестре или бросьте между ними")

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.scale(self.width() / 56, self.height() / 56)
        painter.setPen(QPen(QColor("#783e21"), 2.4))
        painter.setBrush(QColor("#ba642c"))
        painter.drawEllipse(QPointF(28, 28), 26, 26)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor("#f7b755"))
        painter.drawEllipse(QPointF(28, 26), 24.5, 23)
        painter.setBrush(QColor("#ffcf76"))
        painter.drawEllipse(QPointF(26, 23), 20, 18)
        for x, y, r in (
            (16, 18, 3.8),
            (32, 12, 2.7),
            (27, 29, 4.2),
            (43, 25, 3.3),
            (14, 34, 2.5),
            (35, 40, 3.2),
            (23, 43, 2),
        ):
            painter.setBrush(QColor("#69362b"))
            painter.drawEllipse(QPointF(x, y), r, r)
            painter.setBrush(QColor("#af6240"))
            painter.drawEllipse(QPointF(x - 1, y - 1), r * 0.48, r * 0.48)
        painter.end()

    def sync(self) -> None:
        if not self.game.visible:
            self.hide()
            return
        x, y = self.game.pos
        self.move(round(x - self.width() / 2), round(y - self.height() / 2))
        if not self.isVisible():
            self.show()
            self.raise_()

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self.game.phase != "passing":
            self.pin = event.globalPosition().toPoint() - self.geometry().center()
            self.last = time.monotonic()
            self.velocity = (0.0, 0.0)
            self.game.hold(self.game.pos, self.game.area)
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
            self.raise_()

    def move_piece(self, point: QPoint) -> None:
        if self.pin is None:
            return
        pt = point - self.pin
        now = time.monotonic()
        dt = max(0.008, now - self.last)
        pos = (pt.x(), pt.y())
        area = area_at(pos, self.areas)
        if pos != self.game.pos:
            x, y = self.game.pos
            if area == self.game.area:
                self.velocity = ((pos[0] - x) / dt, (pos[1] - y) / dt)
            else:
                self.velocity = (0.0, 0.0)
            self.last = now
        self.game.hold(pos, area)
        self.sync()

    def mouseMoveEvent(self, event):
        self.move_piece(event.globalPosition().toPoint())

    def mouseReleaseEvent(self, event):
        if self.pin is None or event.button() != Qt.MouseButton.LeftButton:
            return
        self.move_piece(event.globalPosition().toPoint())
        self.game.release(self.velocity if time.monotonic() - self.last < 0.11 else (0.0, 0.0))
        self.pin = None
        self.setCursor(Qt.CursorShape.OpenHandCursor)


class Scoreboard(QLabel):
    def __init__(self):
        super().__init__(
            None,
            Qt.WindowType.Tool
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.WindowTransparentForInput
            | Qt.WindowType.WindowDoesNotAcceptFocus,
        )
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setFixedSize(348, 54)
        self.title = ""
        self.last_view = None

    def paintEvent(self, event):
        if self.last_view is None:
            return
        a, b, seconds, _ = self.last_view
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.scale(self.width() / 348, 1)
        p.setPen(QPen(QColor("#464961"), 1))
        p.setBrush(QColor("#202137"))
        p.drawRoundedRect(QRectF(1, 1, 346, 52), 22, 22)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#353752"))
        p.drawRoundedRect(QRectF(110, 9, 128, 36), 15, 15)
        font = QFont("Segoe UI")
        font.setWeight(QFont.Weight.DemiBold)
        for x, w, text, color, size in (
            (9, 62, "Neuro", "#86ecd9", 15),
            (68, 36, str(a), "#ffffff", 20),
            (110, 128, self.title, "#ffe09b" if seconds <= 5 else "#ffffff", 14 if not seconds else 17),
            (244, 36, str(b), "#ffffff", 20),
            (278, 55, "Evil", "#efb3ff", 15),
        ):
            font.setPixelSize(size)
            p.setFont(font)
            p.setPen(QColor(color))
            p.drawText(QRectF(x, 0, w, 52), Qt.AlignmentFlag.AlignCenter, text)
        p.end()

    def sync(self, game: Race, now: float, area: Area) -> None:
        a, b = game.scores["neuro"], game.scores["evil"]
        remaining = game.remaining(now)
        if game.finished and self.last_view and not self.last_view[2]:
            return
        self.display(a, b, remaining, area, game.winner)

    def display(self, a: int, b: int, remaining: int, area: Area, winner: str) -> None:
        state = (a, b, remaining, area)
        if state == self.last_view:
            return
        self.last_view = state
        self.title = f"{remaining} с" if remaining else f"Победила {NAMES[winner]}" if winner else "Ничья"
        self.setText(f"Neuro {a} · {self.title} · {b} Evil")
        self.setFixedWidth(min(area.width, 348))
        self.update()
        self.move(area.x + (area.width - self.width()) // 2, area.y + 16)
        self.show()


class Play:
    def __init__(self, app: DesktopApp):
        self.app = app
        self.attention = Attention()
        self.mode = ""
        self.game: Race | Treat | None = None
        self.board: Scoreboard | None = None
        self.biscuit: Biscuit | None = None
        self.areas: list[Area] = []
        self.variants: set[tuple[str, str]] = set()
        self.blocked = False
        self.focus = ""
        self.companion = False
        self.last_poll = 0.0
        self.until = 0.0

    @property
    def reacting(self) -> bool:
        return bool(self.mode) and self.game is None

    def _exchange(self, event: str, who: str, partner: bool) -> None:
        d = self.app
        key = event, who
        alternate = key in self.variants
        self.variants.symmetric_difference_update({key})
        lines = (
            exchange(event, who, d.recordings.by_id, partner, alternate) if d.cfg.interaction_talk else []
        )
        d.performance.set_lines(event, LABELS[event], lines)

    def watch(self, now: float) -> None:
        d = self.app
        if (
            not d.cfg.cursor_reactions
            or self.blocked
            or d.last_idle >= 300
            or d.cfg.mode != "normal"
            or d.performance.paused
            or wayland()
        ):
            self.attention.clear()
            return
        if now - self.last_poll < (0.09 if d.cfg.profile == "eco" else 0.05):
            return
        self.last_poll = now
        if (
            (d.busy and self.mode != "hover")
            or d.panel.entry.text()
            or d.mic.source
            or "vision_test" in d.jobs.jobs
            or any(p.pin is not None for p in d.pets.values())
        ):
            return
        cursor = cursor_position()
        if cursor is None:
            return
        near = []
        for k, p in d.pets.items():
            if (
                not p.isVisible()
                or (self.mode == "hover" and self.focus != k)
                or p.mode in ("sleep", "jump", "asleep")
                or k in d.habitat.singles
                or p.velocity != 0
                or not p.area().contains(round(cursor[0]), round(cursor[1]))
            ):
                continue
            x, y = center(p)
            dist = math.dist(cursor, (x, y)) / p.size_px
            if dist <= 2:
                near.append((dist, k))
                if abs(cursor[0] - x) > p.size_px * 0.05:
                    p.direction = 1 if cursor[0] > x else -1
                mode = "reach" if dist < 0.94 else "look" if cursor[1] < y else "idle"
                if p.mode != mode:
                    p.action(mode, 0.3, "curious" if k == "neuro" else "neutral")
                p.until = now + 0.3
                if mode == "reach":
                    p.pose_index = min(5, int((now - p.start) * 24))
        who = min(near)[1] if near else ""
        if not self.mode and self.attention.observe(who, now) and d.cfg.interaction_talk:
            self.react(who, "hover", now)

    def react(self, who: str, event: str, now: float) -> None:
        d = self.app
        if (
            d.busy
            or d.performance.paused
            or d.cfg.mode != "normal"
            or self.blocked
            or d.mic.source
            or "vision_test" in d.jobs.jobs
            or d.panel.entry.text()
        ):
            return
        companion = d.pets[other(who)]
        self.focus = who
        converses = d.cfg.sister_reactions and companion.mode != "sleep" and companion.isVisible()
        self.companion = converses and joins_in(who, d.minds)
        self.mode = event
        self.until = now + 1.6
        if event != "hover":
            self.attention.next_chat = max(self.attention.next_chat, now + 30)
        if self.companion:
            companion.face(d.pets[who])
            companion.action("wave" if who == "evil" else "wink", 1.3, "happy")
        self._exchange(reaction_kind(event, who, d.minds), who, converses)

    def start(self, command: str, now: float) -> None:
        d = self.app
        if command == "finish":
            d.panel.status.setText("Игра остановлена.")
            return
        if d.performance.paused or d.cfg.mode not in ("normal", "work") or not d.cfg.activities:
            d.panel.status.setText(
                "Для игры включите совместные действия и снимите паузу в обычном режиме или режиме «Работа»."
            )
            return
        if (
            wayland()
            or self.blocked
            or any(not p.isVisible() or p.pin is not None for p in d.pets.values())
        ):
            d.panel.status.setText("Для игры нужны обе фигурки на рабочем столе Windows или X11.")
            return
        self.areas = desktop_areas()
        players = {}
        for k, p in d.pets.items():
            area = area_at(center(p), self.areas)
            if min(area.width, area.height) <= p.size_px:
                d.panel.status.setText("Для игры уменьшите размер персонажей.")
                return
            players[k] = Runner(area, area.limit(center(p), p.size_px / 2), p.size_px, p.direction)
        d.habitat.cancel(detach=True)
        self.until = now
        self.attention.clear()
        if command == "race":
            self.mode = "race"
            self.game = Race(players, now, d.cfg.cross_screens, d.cfg.climbing)
            self.board = Scoreboard()
            for p in d.pets.values():
                p.setWindowFlag(Qt.WindowType.WindowTransparentForInput, True)
                p.show()
            self._exchange("race", "neuro", True)
        else:
            self.mode = "cookie"
            target = command.removeprefix("feed_") if command.startswith("feed_") else ""
            focus = players[target or "neuro"]
            area = focus.area
            x, y = focus.pos
            if not target and players["evil"].area == area:
                x = (x + players["evil"].pos[0]) / 2
            pos = area.limit((x, y - focus.size * 1.05), focus.size * 0.15)
            self.game = Treat(
                players, area, pos, now, target, d.cfg.cross_screens, d.cfg.climbing, d.cfg.sister_reactions
            )
            self.biscuit = Biscuit(self.game, self.areas)
            self.biscuit.sync()
            d.performance.set_lines("cookie", LABELS["cookie"], [])
            d.panel.status.setText("Перетащите печенье в руки сестре или бросьте между ними.")

    def _social(self, now: float, dt: float) -> None:
        d = self.app
        if self.mode == "hover":
            self.watch(now)
        pet = d.pets[self.focus]
        partner = d.pets[other(self.focus)]
        if (
            self.companion
            and not wayland()
            and pet.area() == partner.area()
            and partner.pin is None
            and not partner.velocity
            and partner.who not in d.habitat.rides
            and partner.who not in d.habitat.singles
        ):
            x, _ = center(pet)
            px, _ = center(partner)
            gap = (pet.width() + partner.width()) * 0.57
            if abs(x - px) > gap + 3 and now < self.until:
                dx = min(abs(x - px) - gap, dt * partner.width() * 0.92)
                partner.direction = 1 if x > px else -1
                if partner.mode != "walk":
                    partner.action("walk", 1.7)
                partner.move(
                    fit(
                        partner.x() + partner.direction * dx,
                        partner.y(),
                        partner.width(),
                        partner.height(),
                        partner.area(),
                    )
                )
            elif partner.mode == "walk":
                partner.action("listen" if d.minds[self.focus].wants_care else "wink", 1.25, "happy")
        for k, p in d.pets.items():
            if d.habitat.advance(k, now, dt):
                continue
            if p.mode == "walk" and p is partner and self.companion and not p.velocity and p.pin is None:
                p.render_frame(now)
                if p.speaking:
                    p.position_bubble()
            else:
                p.tick(now, dt, d.minds[k], d.pets[other(k)])

    def step(self, now: float, dt: float) -> bool:
        """Return True once all visual actions are complete. Speech may still be playing."""
        d = self.app
        game = self.game
        if game is None:
            self._social(now, dt)
            return now >= self.until
        if isinstance(game, Race):
            cursor = cursor_position() if not game.finished else None
            area = area_at(cursor, self.areas) if cursor else game.players["neuro"].area
            if not game.finished:
                if cursor is not None:
                    game.advance(now, dt, cursor, area)
                elif not game.remaining(now):
                    game.finished = True
                if game.finished:
                    for k, p in game.players.items():
                        p.jump = p.route = p.destination = None
                        p.area = area_at(p.pos, self.areas)
                        p.pos = p.area.limit(p.pos, p.r)
                        p.act("dance" if k == game.winner else "sit" if game.winner else "wink", dt)
                    lines = score_lines(game.scores, game.winner, d.recordings.by_id)
                    d.performance.set_lines("result", LABELS["result"], lines)
                    self.until = now + 3
            else:
                for p in game.players.values():
                    if abs(p.pos[1] - p.area.floor(p.r)) > 0.5:
                        p.ground(p.pos[0], dt, p.size)
                    else:
                        p.act(
                            "dance"
                            if p is game.players.get(game.winner)
                            else "sit"
                            if game.winner
                            else "wink",
                            dt,
                        )
                game.make_room()
            self.board.sync(game, now, area)
        else:
            was = game.owner
            game.advance(now, dt, d.minds)
            self.biscuit.sync()
            if game.owner and not was:
                self._exchange("share" if game.shared else "cookie", game.owner, d.cfg.sister_reactions)
        for k, p in game.players.items():
            d.pets[k].follow(p.frame(), now)
        return game.finished and now >= self.until

    def close(self, completed: bool) -> None:
        d = self.app
        if completed and isinstance(self.game, Treat):
            self.game.reward(d.minds)
            d.show_minds()
        if self.board:
            self.board.hide()
            self.board.deleteLater()
            self.board = None
            for p in d.pets.values():
                p.setWindowFlag(Qt.WindowType.WindowTransparentForInput, False)
                p.show()
        if self.biscuit:
            self.biscuit.hide()
            self.biscuit.deleteLater()
            self.biscuit = None
        self.game = None
        self.mode = ""
        self.areas = []
