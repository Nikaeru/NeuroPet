"""Qt audio devices, push-to-talk and explicitly armed screen sampling."""

from __future__ import annotations

import io
import random
import time
import wave
from collections.abc import Callable

from PySide6.QtCore import QBuffer, QIODevice, QObject, QRect, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QColor, QGuiApplication, QImage, QPainter, QRegion
from PySide6.QtMultimedia import (
    QAudioFormat,
    QAudioOutput,
    QAudioSource,
    QMediaCaptureSession,
    QMediaDevices,
    QMediaPlayer,
    QScreenCapture,
    QVideoSink,
)

from . import platforms
from .speech import Audio
from .state import VISION_EDGES, Settings


def audio_id(device):
    return device.id().toHex().data().decode()


class Player(QObject):
    done = Signal()
    level = Signal(float)
    problem = Signal(str)

    def __init__(self):
        super().__init__()
        self.player = None
        self.caption: Callable[[], None] | None = None
        self.queue_ms = self.render_ms = self.start_ms = 0
        self.output_name = ""
        self.error = ""
        self.timeout = QTimer(self, singleShot=True)
        self.timeout.timeout.connect(self.expired)

    def reveal(self):
        caption, self.caption = self.caption, None
        if caption:
            caption()

    def expired(self):
        if self.player and not self.error:
            self.problem.emit("Воспроизведение не завершилось. Проверьте устройство вывода.")
        self.finish()

    def play(self, audio: Audio, cfg: Settings, who: str, caption: Callable[[], None] | None = None):
        self.stop()
        self.caption = caption
        self.output_name = ""
        self.error = ""
        self.audio = audio
        self.queue_ms, self.render_ms = audio.queue_ms, audio.render_ms
        self.start_ms = 0
        self.started = time.monotonic()
        if not audio.wav and not audio.file:
            self.timeout.start(audio.ms)
            self.reveal()
            return
        self.player = p = QMediaPlayer(self)
        self.output = QAudioOutput(p)
        for device in QMediaDevices.audioOutputs():
            if audio_id(device) == cfg.device:
                self.output.setDevice(device)
                break
        if self.output.device().isNull():
            self.fail(p, "Нет устройства вывода. Проверьте раздел «Голоса».")
            return
        self.output_name = self.output.device().description()
        self.output.setVolume(cfg.volumes[who] / 100)
        p.setAudioOutput(self.output)
        p.positionChanged.connect(lambda pos: self.position(p, pos))
        p.mediaStatusChanged.connect(lambda status: self.status(p, status))
        p.errorOccurred.connect(lambda *_: self.fail(p))
        self.timeout.start(int(audio.ms * 100 / cfg.speed) + 2200)
        if audio.file:
            p.setSource(QUrl.fromLocalFile(str(audio.file)))
        else:
            self.buffer = QBuffer(p)
            self.buffer.setData(audio.wav)
            self.buffer.open(QIODevice.OpenModeFlag.ReadOnly)
            p.setSourceDevice(self.buffer)
        p.setPlaybackRate(cfg.speed / 100)
        p.play()

    def status(self, p, status):
        if p is self.player and status == QMediaPlayer.MediaStatus.BufferedMedia:
            self.reveal()
        if p is self.player and status == QMediaPlayer.MediaStatus.EndOfMedia:
            self.finish()
        if status == QMediaPlayer.MediaStatus.InvalidMedia:
            self.fail(p)

    def fail(self, p, message=""):
        if p is self.player and not self.error:
            self.error = message or "Ошибка воспроизведения · " + (
                p.errorString() or "проверьте устройство вывода"
            )
            self.timeout.start(min(9500, max(1600, self.audio.ms)))
            self.problem.emit(self.error)
            self.reveal()

    def position(self, p, pos):
        if p is self.player and pos > 0 and not self.start_ms:
            self.start_ms = max(1, round((time.monotonic() - self.started) * 1000))
            self.reveal()
        if p is self.player and self.audio.levels:
            self.level.emit(self.audio.levels[min(len(self.audio.levels) - 1, int(pos * 30 / 1000))])

    def stop(self):
        self.caption = None
        self.timeout.stop()
        if self.player:
            p, self.player = self.player, None
            p.stop()
            p.deleteLater()
        self.level.emit(0)

    def finish(self):
        self.reveal()
        self.stop()
        self.done.emit()


class Recorder(QObject):
    ready = Signal(bytes)
    problem = Signal(str)

    def __init__(self):
        super().__init__()
        self.source = None
        self.limit = QTimer(self, singleShot=True)
        self.limit.timeout.connect(self.end)

    def start(self):
        device = QMediaDevices.defaultAudioInput()
        fmt = QAudioFormat()
        fmt.setSampleRate(16000)
        fmt.setChannelCount(1)
        fmt.setSampleFormat(QAudioFormat.SampleFormat.Int16)
        if device.isNull() or not device.isFormatSupported(fmt):
            self.problem.emit("Нужен доступный микрофон с поддержкой 16 кГц, моно.")
            return
        self.buffer = QBuffer(self)
        self.buffer.open(QIODevice.OpenModeFlag.WriteOnly)
        self.source = QAudioSource(device, fmt, self)
        self.source.start(self.buffer)
        self.limit.start(30000)

    def end(self, send=True):
        if not self.source:
            return
        self.limit.stop()
        self.source.stop()
        self.source.deleteLater()
        self.source = None
        self.buffer.close()
        pcm = bytes(self.buffer.data())
        self.buffer.deleteLater()
        if not send:
            return
        if len(pcm) < 4000:
            self.problem.emit("Нет звука. Удерживайте кнопку во время речи.")
            return
        buf = io.BytesIO()
        with wave.open(buf, "wb") as w:
            w.setparams((1, 2, 16000, 0, "NONE", ""))
            w.writeframes(pcm)
        self.ready.emit(buf.getvalue())


def screen_id(screen):
    return "|".join((screen.name(), screen.manufacturer(), screen.serialNumber()))


def wayland():
    return QGuiApplication.platformName().startswith("wayland")


def thumbnail(image: QImage) -> bytes:
    thumb = image.scaled(
        48, 27, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation
    ).convertToFormat(QImage.Format.Format_Grayscale8)
    return bytes(thumb.constBits())


def changed(old: bytes, new: bytes) -> bool:
    return (
        not old or len(old) != len(new) or sum(abs(a - b) > 18 for a, b in zip(old, new)) > len(new) * 0.045
    )


def jpeg(image: QImage, max_edge: int = VISION_EDGES[0]) -> bytes:
    if max(image.width(), image.height()) > max_edge:
        image = image.scaled(
            max_edge,
            max_edge,
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
    buf = QBuffer()
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    if not image.save(buf, "JPEG", 82):
        return b""
    return bytes(buf.data())


def vision_test_image() -> tuple[bytes, list[str]]:
    palette = {
        "red": "#ed2020",
        "blue": "#1035ed",
        "green": "#00ba31",
        "yellow": "#ffff10",
        "black": "#000000",
        "white": "#ffffff",
    }
    colors = random.sample(list(palette), 4)
    image = QImage(384, 256, QImage.Format.Format_RGB888)
    painter = QPainter(image)
    for i, name in enumerate(colors):
        painter.fillRect(i * 96, 0, 96, 256, QColor(palette[name]))
    painter.end()
    return jpeg(image), colors


def region_for(screen, area: dict) -> QRect:
    """Region is relative to the selected display in logical pixels. Fail closed after display changes."""
    bounds = QRect(0, 0, screen.size().width(), screen.size().height())
    if not area:
        return bounds
    box = area.get("box")
    if (
        area.get("monitor") != screen_id(screen)
        or area.get("size") != [bounds.width(), bounds.height()]
        or area.get("scale") != screen.devicePixelRatio()
        or not isinstance(box, list)
        or len(box) != 4
        or not all(type(v) is int and 0 <= v <= 100000 for v in box)
    ):
        return QRect()
    rect = QRect(*box)
    return rect if rect.width() >= 96 and rect.height() >= 72 and bounds.contains(rect) else QRect()


def mask_windows(image: QImage, region: QRect, windows: list[QRect]) -> bool:
    """Use logical desktop coordinates, including negative origins and fractional scaling."""
    painter = QPainter(image)
    if not painter.isActive():
        return False
    visible = QRegion(region)
    for window in windows:
        overlap = region.intersected(window.adjusted(-3, -3, 3, 3))
        if not overlap.isEmpty():
            painter.fillRect(overlap.translated(-region.topLeft()), QColor("#21252c"))
            visible -= QRegion(overlap)
    painter.end()
    return not visible.isEmpty()


class Vision(QObject):
    """No frames are written to files. A new monitor always requires a new consent."""

    stopped = Signal()
    frame = Signal(bytes)

    def __init__(self, schedule: Callable[[], None] | None = None):
        super().__init__()
        self.active = False
        self.allowed = lambda force: True
        self.windows = lambda: []
        self.region = QRect()
        self.geometry = QRect()
        self.scale = 1.0
        self.max_edge = VISION_EDGES[0]
        self.identifier = ""
        self.previous = b""
        self.obscured = False
        self.screen = None
        self.portal = None
        self.timer = QTimer(self)
        self.timer.timeout.connect(schedule or self.automatic)
        QGuiApplication.instance().screenRemoved.connect(self.removed)

    def removed(self, s):
        if self.active and (s == self.screen or self.portal):
            self.pause()

    def start(
        self,
        identifier: str,
        interval: int,
        area: dict | None = None,
        automatic: bool = True,
        max_edge: int = VISION_EDGES[0],
    ) -> bool:
        self.pause()
        if max_edge not in VISION_EDGES:
            return False
        self.max_edge = max_edge
        if wayland():
            if area or identifier != "portal":
                return False
            self.portal = QScreenCapture(self)
            self.sink = QVideoSink(self.portal)
            self.session = QMediaCaptureSession(self.portal)
            self.session.setScreenCapture(self.portal)
            self.session.setVideoSink(self.sink)
            self.portal.errorOccurred.connect(self.pause)
            self.active = True
            self.portal.start()
            if not self.active:
                return False
        else:
            matches = [s for s in QGuiApplication.screens() if screen_id(s) == identifier]
            if len(matches) != 1:
                return False
            region = region_for(matches[0], area or {})
            if region.isEmpty():
                return False
            self.screen = matches[0]
            self.region = region
            self.geometry = self.screen.geometry()
            self.scale = self.screen.devicePixelRatio()
            self.identifier = identifier
        self.active = True
        if automatic:
            self.timer.start(max(10, interval) * 1000)
        return True

    def valid(self) -> bool:
        if not self.active:
            return False
        if self.portal:
            return True
        return bool(
            self.screen
            and self.screen in QGuiApplication.screens()
            and self.geometry == self.screen.geometry()
            and self.scale == self.screen.devicePixelRatio()
            and self.identifier == screen_id(self.screen)
        )

    def pause(self):
        self.timer.stop()
        self.screen = None
        self.region = QRect()
        self.geometry = QRect()
        self.identifier = ""
        self.previous = b""
        self.obscured = False
        was = self.active
        self.active = False
        if self.portal:
            portal, self.portal = self.portal, None
            portal.errorOccurred.disconnect(self.pause)
            portal.stop()
            portal.deleteLater()
            self.session = self.sink = None
        if was:
            self.stopped.emit()

    def automatic(self):
        data = self.sample()
        if data:
            self.frame.emit(data)

    def sample(self, force=False) -> bytes | None:
        self.obscured = False
        if not self.active or (not force and not self.timer.isActive()):
            return
        if not self.valid() or platforms.locked():
            self.pause()
            return
        if not self.allowed(force):
            return
        if self.portal:
            image = self.sink.videoFrame().toImage()
        else:
            image = self.screen.grabWindow(0, *self.region.getRect()).toImage()
            if (
                abs(image.width() - self.region.width() * self.scale) > 1
                or abs(image.height() - self.region.height() * self.scale) > 1
            ):
                self.pause()
                return
            image.setDevicePixelRatio(self.scale)
            if not mask_windows(image, self.region.translated(self.geometry.topLeft()), self.windows()):
                self.obscured = True
                return
        if image.isNull() or not self.valid() or platforms.locked():
            self.pause()
            return
        small = thumbnail(image)
        if not force and not changed(self.previous, small):
            return
        data = jpeg(image, self.max_edge)
        if data:
            self.previous = small
            return data
        self.pause()
