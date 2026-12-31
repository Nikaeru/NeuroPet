from __future__ import annotations

import os
import sys
import tempfile
import time
from pathlib import Path


def check_cpu(app, desktop):
    """Run the same two preview buttons with muted output and the approved local engine."""
    from PySide6.QtCore import QTimer

    pending = iter(("neuro", "evil"))
    peak = 0.0
    player = desktop.speech

    def level(value):
        nonlocal peak
        peak = max(peak, value)

    def start_next():
        nonlocal peak
        peak = 0.0
        who = next(pending, None)
        if who is None:
            app.exit(0)
        else:
            desktop.preview(who, "cpu")

    def finished():
        if sys.stdout:
            print(desktop.last_voice, player.output_name, player.audio.ms, peak, flush=True)
        if not player.audio.wav or not player.output_name or peak <= 0:
            app.exit(3)
            return
        QTimer.singleShot(0, start_next)

    player.level.connect(level)
    player.done.connect(finished)
    player.problem.connect(lambda *_: app.exit(4))

    def warmed(_, error):
        if error or desktop.voices.loaded_voices != {"neuro", "evil"} or desktop.voices.idle:
            app.exit(7)
            return
        if sys.stdout:
            print(f"CPU warmup {time.monotonic() - started:.2f}s", flush=True)
        start_next()

    started = time.monotonic()
    desktop.jobs.start("warm", desktop.voices.warm(desktop.pack, desktop.cfg), warmed)
    QTimer.singleShot(400000, lambda: app.exit(5))


def main():
    smoke = "--smoke" in sys.argv
    cpu_test = smoke and "--cpu" in sys.argv
    vision_test = smoke and "--vision" in sys.argv and not cpu_test
    if smoke:
        os.environ["QT_QPA_PLATFORM"] = "offscreen"
    from PySide6.QtCore import QLockFile, QStandardPaths, Qt, QTimer
    from PySide6.QtGui import QFontDatabase
    from PySide6.QtWidgets import QApplication, QMessageBox

    from .controller import DesktopApp

    app = QApplication([sys.argv[0]])
    app.setApplicationName("NeuroPet")
    app.setOrganizationName("NeuroPetDesktop")
    app.setQuitOnLastWindowClosed(False)
    app.setStyle("Fusion")
    tmp = None
    if smoke:
        tmp = tempfile.TemporaryDirectory()
        root = Path(tmp.name)
        if cpu_test or vision_test:
            from .state import Settings

            saved = Settings.load(
                Path(QStandardPaths.writableLocation(QStandardPaths.StandardLocation.AppLocalDataLocation))
            )
        if cpu_test:
            if not saved.allow_cpu:
                return 2
            Settings(
                pack=saved.pack,
                cpu_engine=saved.cpu_engine,
                cpu_python=saved.cpu_python,
                allow_cpu=True,
                profile="quality",
                voice="cpu",
                device=saved.device,
                volumes={"neuro": 0, "evil": 0},
                mode="work",
            ).save(root)
        elif vision_test:
            if not saved.vision_model:
                return 2
            Settings(
                vision_url=saved.vision_url,
                vision_model=saved.vision_model,
                vision_timeout=saved.vision_timeout,
                mode="work",
                voice="off",
            ).save(root)
        elif "--pack" in sys.argv:
            from .state import Settings

            Settings(pack=sys.argv[sys.argv.index("--pack") + 1]).save(root)
        if os.name == "nt":
            for face in ("segoeui", "segoeuib", "seguisb"):
                QFontDatabase.addApplicationFont("C:/Windows/Fonts/" + face + ".ttf")
    else:
        root = Path(QStandardPaths.writableLocation(QStandardPaths.StandardLocation.AppLocalDataLocation))
    root.mkdir(exist_ok=True, parents=True)
    lock = QLockFile(str(root / "session.lock"))
    if not lock.tryLock(0):
        QMessageBox.information(None, "NeuroPet", "Приложение уже работает. Откройте его из трея.")
        return 1
    errors = []
    if smoke:

        def err(*info):
            errors.append(info)
            if sys.stderr:
                sys.__excepthook__(*info)
            app.exit(1)

        sys.excepthook = err
    desktop = DesktopApp(root, smoke)
    app.aboutToQuit.connect(desktop.shutdown)
    if cpu_test:
        check_cpu(app, desktop)
    elif vision_test:
        desktop.vision_checked.connect(lambda ok: app.exit(0 if ok and not desktop.vision.active else 6))
        QTimer.singleShot(100, desktop.panel.test_sight.click)
        watchdog = QTimer(app, singleShot=True)
        watchdog.setTimerType(Qt.TimerType.PreciseTimer)
        watchdog.timeout.connect(lambda: app.exit(5))
        watchdog.start((desktop.cfg.vision_timeout + 10) * 1000)
    elif smoke:
        pack_test = "--pack" in sys.argv
        if pack_test:

            def muted(sound, cfg, who, caption):
                caption()
                if not (sound.wav or sound.file) or not desktop.recordings.scenes:
                    raise RuntimeError("English recordings unavailable")
                if not all(p.sheet.get("idle") for p in desktop.pets.values()):
                    raise RuntimeError("Sprites unavailable")

            desktop.speech.play = muted

        def check_motion():
            desktop.panel.select(0)
            desktop.cfg.voice = "off"
            if pack_test:
                # The previous check intercepted playback to verify the recording.
                del desktop.speech.play
            desktop.submit("Обнимитесь", "both")
            pair = desktop.performance
            if not pair.active:
                raise RuntimeError("Could not start pair motion")
            track = pair.motion.tracks[pair.motion.lead]
            cue = next(leg.start for leg in track.legs if leg.pose == "hug")
            pair.advance(time.monotonic(), cue + 0.1)
            if not desktop.speaker or sum(p.isVisible() for p in desktop.pets.values()) != (
                1 if pair.joined else 2
            ):
                raise RuntimeError("Incorrect pair frame")
            desktop.panel.pause_pair.click()
            if desktop.busy or not all(p.isVisible() for p in desktop.pets.values()):
                raise RuntimeError("Pause failed to restore both pets")
            desktop.panel.pause_pair.click()
            desktop.submit("Поймайте курсор", "both")
            game = pair.live.game
            if not game or not pair.live.board:
                raise RuntimeError("Cursor game did not start")
            pair.advance(game.start + 20, 0.02)
            if pair.kind != "result" or not pair.live.board.isVisible():
                raise RuntimeError("Scoreboard unavailable")
            desktop.submit("Угостить Evil", "both")
            game = pair.live.game
            if not game or not pair.live.biscuit:
                raise RuntimeError("Treat did not appear")
            for i in range(23):
                pair.advance(game.start + i * 0.06, 0.06)
            if game.owner != "evil" or desktop.pets["evil"].mode != "bite0":
                raise RuntimeError("Treat did not reach Evil")
            desktop.submit("Закончить игру", "both")
            if desktop.busy or pair.live.biscuit or pair.live.board:
                raise RuntimeError("Game cleanup failed")
            from .ledges import Window, ledges

            h = desktop.habitat
            h.edges = ledges([Window(1, 100, 260, 700, 535)], h.areas, h.size)
            desktop.submit("Сядьте на окно", "both")
            if not pair.outing:
                raise RuntimeError("No window scene")
            pair.advance(time.monotonic(), pair.outing.start + 1)
            if len(h.rides) != 2 or any(p.mode != "dangle" for p in desktop.pets.values()):
                raise RuntimeError("Could not sit on a test window")
            desktop.submit("Камень, ножницы, бумага", "both")
            pair.advance(time.monotonic(), pair.outing.start + 2.35)
            if not pair.board or any(p.mode != "rps" or p.pose_index < 67 for p in desktop.pets.values()):
                raise RuntimeError("Hand reveal failed")
            h.edges = []
            pair.advance(time.monotonic(), 0.02)
            if pair.active or pair.board or len(h.singles) != 2:
                raise RuntimeError("Lost platform recovery failed")
            app.exit(0)

        def check_support():
            if not desktop.prepared:
                QTimer.singleShot(30, check_support)
                return
            if (
                desktop.speaker != "evil"
                or desktop.plan.style != "care"
                or desktop.minds["neuro"].sister <= 65
            ):
                raise RuntimeError("Support scene did not reach the listener")
            desktop.speech.finish()
            if desktop.speaker != "neuro" or desktop.minds["evil"].sister <= 65:
                raise RuntimeError("Support reply was not shown")
            desktop.interrupt()
            check_motion()

        def check():
            if not desktop.speaker or not all(
                p.isVisible() and not p.art.isNull() for p in desktop.pets.values()
            ):
                raise RuntimeError("Desktop self-test failed")
            desktop.interrupt()
            for i in range(desktop.panel.stack.count()):
                desktop.panel.select(i)
            if pack_test:
                check_motion()
                return
            desktop.panel.select(0)
            desktop.cfg.voice = "off"
            desktop.minds["neuro"].irritation = 50
            desktop.panel.discuss.click()
            QTimer.singleShot(30, check_support)

        QTimer.singleShot(100, lambda: desktop.submit("Привет", "neuro"))
        QTimer.singleShot(2500 if pack_test else 900, check)
        QTimer.singleShot(7000, lambda: app.exit(1))
    result = app.exec()
    desktop.shutdown()
    lock.unlock()
    if tmp:
        tmp.cleanup()
    if smoke and sys.stdout:
        print("Smoke OK" if not errors and not result else "Smoke failed")
    return 1 if errors else result


if __name__ == "__main__":
    sys.exit(main())
