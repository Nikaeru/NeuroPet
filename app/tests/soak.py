"""Opt-in accelerated 30-minute desktop scenario. No external server or desktop access."""

import math
import random
import time

from neuropet import play
from neuropet.controller import DesktopApp
from neuropet.ledges import Window, ledges
from neuropet.state import Settings

FPS = 30
SCENES = ("perch", "race", "parkour", "hug", "feed_evil", "assist", "rps", "tour", "feed_neuro", "nap")


def test_thirty_minutes(qt, tmp_path, monkeypatch):
    state = random.getstate()
    random.seed(731)
    Settings(voice="off", local_model="", vision_model="", memory=False).save(tmp_path)
    d = DesktopApp(tmp_path, True)
    h, pair = d.habitat, d.performance
    d.animation.stop()
    d.second.stop()
    start = time.monotonic()
    cursor = (400, 350)
    monkeypatch.setattr(play, "cursor_position", lambda: cursor)
    turns = stops = 0
    try:
        for i in range(30 * 60 * FPS):
            moment = i / FPS
            now = start + moment
            round_no, frame = divmod(i, 30 * FPS)
            cursor = (400 + 330 * math.sin(moment), 320 + 245 * math.cos(moment * 0.7))
            if i % 3 == 0:
                x = round(45 + 20 * math.sin(moment))
                windows = [Window(10, x, 210, x + 310, 440), Window(12, 420, 275, 760, 615)]
                if 15 * FPS <= frame < 17 * FPS:
                    windows.insert(0, Window(90, 165, 80, 265, 580, False))
                if 20 * FPS <= frame < 22 * FPS:
                    windows.clear()
                h.edges = ledges(windows, h.areas, h.size)
            if frame == 0:
                d.interrupt()
                command = SCENES[round_no % len(SCENES)]
                if command.startswith("feed") or command == "race":
                    pair.live.start(command, now)
                else:
                    assert pair.start(command)
                assert pair.active
            if frame == 5 * FPS and round_no % 3 == 0:
                d.pause_pair(True)
                assert not pair.active and not d.speaker and not d.speech.caption
                d.pause_pair(False)
                stops += 1
            if pair.active:
                pair.advance(now, 1 / FPS)
            else:
                if i % FPS == 0:
                    h.start_due(now)
                for k in d.pets:
                    h.advance(k, now, 1 / FPS)
            if i % 60 == 59 and d.speaker:
                d.speech.finish()
                turns += 1
            if i % 15 == 0:
                qt.processEvents()
                assert not d.vision.active and not d.mic.source
                assert len(d.history) <= 12 and not d.jobs.jobs
                assert all(math.isfinite(v) for k in d.pets for v in h.position(k))
        d.interrupt()
        assert turns > 100 and stops == 20
        assert not pair.active and not d.busy and not pair.board and not pair.live.game
        print(f"{i + 1} frames, {turns} lines, {stops} pauses, {round_no + 1} starts")
    finally:
        d.shutdown()
        d.panel.close()
        qt.processEvents()
        random.setstate(state)
    assert not d.jobs.thread.is_alive() and d.voices.process is None


def test_muted_playback_and_subtitle_lifecycle(qt, tmp_path):
    """Use a real Qt audio output and synthetic PCM, with the volume set to zero."""
    import io
    import wave

    import pytest
    from PySide6.QtCore import QEventLoop, QTimer
    from PySide6.QtMultimedia import QMediaDevices

    from neuropet.dialogue import Line
    from neuropet.speech import audio

    if QMediaDevices.defaultAudioOutput().isNull():
        pytest.skip("No output device")
    stream = io.BytesIO()
    with wave.open(stream, "wb") as w:
        w.setparams((1, 2, 24000, 0, "NONE", ""))
        w.writeframes(b"\x00\x01" * 12000)
    sound = audio(stream.getvalue(), "Test")
    Settings(voice="off", mode="work", volumes={"neuro": 0, "evil": 0}).save(tmp_path)
    d = DesktopApp(tmp_path, True)
    loop = QEventLoop()
    timeout = QTimer(singleShot=True)
    timeout.timeout.connect(loop.quit)
    shown = []

    def on_level(value):
        if value > 0 and d.speaker and d.pets[d.speaker].bubble.isVisible():
            shown.append(d.speaker)

    d.speech.level.connect(on_level)
    d.speech.done.connect(loop.quit)
    try:
        for index in range(10):
            who = "neuro" if index % 2 == 0 else "evil"
            line = Line(who, "Example", f"Проверка {index}")
            d.prepared = (line, sound)
            d.present()
            timeout.start(4000)
            if index % 3 == 0:

                def interrupt():
                    d.interrupt()
                    loop.quit()

                QTimer.singleShot(60, interrupt)
            loop.exec()
            assert timeout.isActive() and not d.speech.error
            timeout.stop()
            assert not d.speaker and not d.speech.caption and not d.pets[who].bubble.isVisible()
            if index % 3:
                assert line.ru in d.panel.chat.toPlainText()
                assert d.speech.start_ms > 0
        assert set(shown) == {"neuro", "evil"}
    finally:
        d.shutdown()
        d.panel.close()
        qt.processEvents()
