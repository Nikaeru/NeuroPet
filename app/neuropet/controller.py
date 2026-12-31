from __future__ import annotations

import asyncio
import copy
import random
import re
import sqlite3
import time
from pathlib import Path

import psutil
from PySide6.QtCore import QEvent, QObject, QStandardPaths, Qt, QTimer, Signal
from PySide6.QtGui import QGuiApplication, QIcon
from PySide6.QtWidgets import QApplication, QMenu, QMessageBox, QSystemTrayIcon

from . import addon, platforms
from .activities import COMMANDS, MENU
from .ai import vision_error
from .assets import Pack, discover
from .behavior import STYLES, Mind, choose_style
from .connections import Connections
from .desktop import Pet, robot
from .dialogue import ALIASES, Initiative, Line, expressive, other, prompt, recipient, response
from .habitat import Habitat
from .jobs import Jobs
from .media import Player, Recorder, Vision, region_for, screen_id, vision_test_image, wayland
from .observation import Reactions, screen_question
from .outings import WINDOW_COMMANDS, WINDOW_MENU
from .performance import Performance
from .recordings import Recordings
from .replies import PLAY_COMMANDS, PLAY_MENU
from .speech import Audio, Voices, recording
from .state import NAMES, SENSITIVE, Memory, Secrets, Settings, endpoint, normalize
from .ui import AreaPicker, Panel

DISCUSSION = re.compile(r"^(обсудите|поговорите|discuss)\b[\s,:—-]*", re.I)


class DesktopApp(QObject):
    vision_checked = Signal(bool)

    def __init__(self, root: Path, smoke=False):
        super().__init__()
        self.root = root
        self.cfg = Settings.load(root)
        if not smoke and not (root / "settings.json").exists():
            downloads = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DownloadLocation)
            self.cfg.pack = discover(
                *platforms.resource_roots(), Path(downloads or Path.home() / "Downloads")
            )
        self.secrets = Secrets()
        self.memory = Memory(root / "memory.sqlite")
        self.load_minds()
        self.pack = Pack(self.cfg.pack)
        self.recordings = Recordings(self.pack)
        self.jobs = Jobs()
        self.smoke = smoke
        self.links = Connections(self.jobs, self.network_changed)
        self.frame_rate = 0.0
        self.frame_start = time.monotonic()
        self.frames = 0
        self.vision_waiting = False
        self.voices = Voices()
        self.speech = Player()
        self.mic = Recorder()
        self.vision = Vision(self.scheduled_sample)
        self.vision_started = 0.0
        self.vision_manual = False
        self.vision.allowed = self.can_sample
        self.vision.windows = self.masked_windows
        self.reactions = Reactions()
        self.selecting_area = False
        self.plan = Initiative()
        self.scope = "both"
        self.histories: dict[str, list[dict[str, str]]] = {k: [] for k in ("both", *NAMES)}
        self.to_remember: list[tuple[str, str]] = []
        self.offline_scene = False
        self.revisit = False
        self.pending = False
        self.speaker = None
        self.prepared = None
        self.private = False
        self.topic = ""
        self.closed = False
        self.last_idle = 0
        self.last_owner = "evil"
        self.last_ai = "Ожидание"
        self.last_voice = "Ожидание"
        self.tts_started = 0.0
        self.tts_who = ""
        self.previewing = False
        self.process = psutil.Process()
        self.meter = psutil.Process()
        self.meter.cpu_percent()
        self.pets = {k: Pet(k) for k in NAMES}
        self.performance = Performance(self)
        self.habitat = Habitat(self, smoke)
        self.panel = p = Panel()
        p.pack_changed(self.pack, self.cfg)
        p.voice_status(self.pack, self.cfg)
        p.load(self.cfg)
        p.show_memory(self.memory.all())
        p.saved.connect(self.apply)
        p.pet.connect(lambda who: self.react(who, "pet"))
        p.reset_bonds.connect(self.reset_bonds)
        p.submit.connect(self.submit)
        p.entry.textChanged.connect(self.draft_changed)
        p.probe.connect(self.probe)
        p.reconnect.clicked.connect(self.reconnect)
        p.self_check.clicked.connect(self.self_check)
        p.stop.clicked.connect(self.interrupt)
        p.pause_pair.clicked.connect(self.pause_pair)
        p.hush.clicked.connect(self.quiet)
        p.hold.connect(self.record)
        p.try_voice.connect(self.preview)
        p.sample.connect(self.look)
        p.toggle_vision.connect(self.toggle_vision)
        p.select_area.connect(self.choose_area)
        p.test_vision.connect(self.test_vision)
        for key in (
            "vision_url",
            "vision_model",
            "vision_timeout",
            "vision_max_edge",
            "monitor",
            "vision_auto",
            "capture_interval",
            "vision_cooldown",
            "vision_voice",
        ):
            field = p.controls[key]
            if key == "vision_url":
                field.textChanged.connect(self.vision_options_changed)
            elif key in ("vision_model", "monitor", "vision_max_edge"):
                field.currentTextChanged.connect(self.vision_options_changed)
            elif key in ("vision_auto", "vision_voice"):
                field.toggled.connect(self.vision_options_changed)
            else:
                field.valueChanged.connect(self.vision_options_changed)
        p.reset_area.clicked.connect(self.vision_options_changed)
        p.clear_chat.connect(self.clear_chat)
        p.clear_memory.connect(self.forget_all)
        p.edit_memory.connect(self.edit)
        p.remove_memory.connect(self.remove)
        p.import_pack.connect(self.reset_pets)
        p.import_voice.connect(self.install_voice)
        p.key_change.connect(self.forget_key)
        p.exit_requested.connect(lambda: QApplication.exit(0))
        self.jobs.preview.connect(self.partial)
        self.mic.ready.connect(self.transcribe)
        self.mic.problem.connect(p.status.setText)
        self.speech.level.connect(self.level)
        self.speech.done.connect(self.after_line)
        self.speech.problem.connect(self.playback_error)
        self.vision.frame.connect(self.describe)
        self.vision.stopped.connect(self.disarmed)
        self.indicator = None
        self.menu = QMenu()
        self.tray = QSystemTrayIcon(QIcon(robot("neuro")), self)
        self.menu.addAction("Открыть NeuroPet", lambda: p.open_chat())
        self.menu.addAction("Вернуть питомцев", self.reset_pets)
        actions = self.menu.addMenu("Совместные действия")
        for text in MENU:
            actions.addAction(text, lambda _=False, t=text: self.submit(t, "both"))
        windows = self.menu.addMenu("Жизнь на окнах")
        for text in WINDOW_MENU:
            windows.addAction(text, lambda _=False, t=text: self.submit(t, "both"))
        games = self.menu.addMenu("Игры с сёстрами")
        for text in PLAY_MENU:
            games.addAction(text, lambda _=False, t=text: self.submit(t, "both"))
        self.pause_action = self.menu.addAction("Пауза для сестёр")
        self.pause_action.setCheckable(True)
        self.pause_action.triggered.connect(self.pause_pair)
        self.menu.addAction("Прервать разговор", self.interrupt)
        self.mute = self.menu.addAction("Тишина")
        self.mute.setCheckable(True)
        self.mute.triggered.connect(self.quiet)
        self.pause = self.menu.addAction("Приостановить обзор", self.vision.pause)
        self.pause.setEnabled(False)
        self.look_action = self.menu.addAction("Посмотри сейчас", lambda: self.look())
        self.look_action.setEnabled(False)
        self.menu.addSeparator()
        self.menu.addAction("Выход", lambda: QApplication.exit(0))
        self.tray.setContextMenu(self.menu)
        self.tray.setToolTip("NeuroPet")
        self.tray.activated.connect(
            lambda reason: p.open_chat() if reason == QSystemTrayIcon.ActivationReason.Trigger else None
        )
        if not smoke and QSystemTrayIcon.isSystemTrayAvailable():
            self.tray.show()
            p.allow_close = True
        for pet in self.pets.values():
            pet.interact.connect(self.react)
            pet.held.connect(self.performance.held)
            pet.menu.connect(self.menu.popup)
            pet.moved.connect(self.positions)
        self.animation = QTimer(self)
        self.animation.setTimerType(Qt.TimerType.PreciseTimer)
        self.animation.timeout.connect(self.animate)
        self.second = QTimer(self)
        self.second.timeout.connect(self.tick)
        self.second.start(1000)
        self.remember = QTimer(self, singleShot=True)
        self.remember.timeout.connect(self.extract)
        self.last = time.monotonic()
        self.configure(True)
        self.links.configure(self.cfg, not smoke)
        self.plan.reset(self.last, self.cfg, self.minds)
        QGuiApplication.instance().screenRemoved.connect(self.recover)
        for screen in QGuiApplication.screens():
            self.track_screen(screen)
        QGuiApplication.instance().screenAdded.connect(self.add_screen)
        self.welcome()
        self.show_minds()
        p.show()
        self.stats()
        if not smoke:
            self.warm_voices()

    def welcome(self):
        self.panel.message("neuro", "Привет! Я Neuro. Мы с Эвил уже нашли себе местечко на твоём экране.")
        self.panel.message("evil", "Я заняла правую сторону. Договор аренды у меня.")
        status = "Для свободного разговора выберите сервер на вкладке «Модели»."
        if self.recordings.scenes:
            status = "Голоса подключены. Нажмите «Поговорите вдвоём», чтобы послушать диалог."
        self.panel.status.setText(status if not self.cfg.chat[1] else "Готово")

    def track_screen(self, screen):
        screen.availableGeometryChanged.connect(self.recover)
        screen.geometryChanged.connect(self.recover)
        screen.logicalDotsPerInchChanged.connect(self.recover)

    def add_screen(self, screen):
        self.track_screen(screen)
        self.recover()

    def recover(self, *_):
        if self.closed:
            return
        self.performance.stop()
        self.habitat.reset()
        for pet in self.pets.values():
            pet.recover()

    def positions(self):
        self.cfg.positions = {k: [p.x(), p.y()] for k, p in self.pets.items()}

    def reset_pets(self):
        self.cfg.positions = {}
        if self.cfg.mode == "game":
            self.cfg.mode = "normal"
            self.panel.controls["mode"].setCurrentIndex(0)
        self.configure(True)

    def configure(self, restore=False):
        self.performance.stop()
        for pet in self.pets.values():
            pet.configure(self.cfg, self.pack, restore)
            pet.setVisible(self.cfg.mode != "game")
        self.habitat.reset()
        self.animation.start(33 if self.cfg.profile == "eco" else 17)
        self.mute.setChecked(self.cfg.mode == "silent")
        self.panel.hush.setChecked(self.cfg.mode == "silent")
        self.panel.connection.setText(
            ("Облако" if self.cfg.cloud else "Локальный ИИ") if self.cfg.chat[1] else "Автономно"
        )

    def ask(self, title, body):
        return (
            QMessageBox.question(
                self.panel,
                title,
                body,
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            == QMessageBox.StandardButton.Yes
        )

    def apply(self):
        cfg = copy.deepcopy(self.cfg)
        p = self.panel
        try:
            p.read(cfg)
            if cfg.cloud and not cfg.cloud_model:
                raise ValueError("Укажите облачную модель.")
            if cfg.cloud and (not self.cfg.cloud or cfg.cloud_url != self.cfg.cloud_url):
                if not self.ask(
                    "Облачный чат",
                    f"Отправлять новые диалоги на {cfg.cloud_url}? Запросы могут быть платными. Наблюдения, память и записи останутся на этом устройстве.",
                ):
                    return
            pack_changed = cfg.pack != self.cfg.pack
            if pack_changed and cfg.pack and not Path(cfg.pack).is_dir():
                raise ValueError("Папка ресурсов не найдена.")
            trust_cpu = cfg.allow_cpu and (
                pack_changed
                or not self.cfg.allow_cpu
                or cfg.cpu_python != self.cfg.cpu_python
                or cfg.cpu_engine != self.cfg.cpu_engine
            )
            trust_gpu = cfg.gpu_python and (
                cfg.gpu_python != self.cfg.gpu_python or cfg.gpu_model != self.cfg.gpu_model
            )
            if trust_cpu or trust_gpu:
                if not self.ask(
                    "Локальные ресурсы",
                    "Для синтеза приложение запускает Python и библиотеки из выбранных папок. Вы доверяете источнику этих файлов?",
                ):
                    return
            if cfg.startup != self.cfg.startup:
                platforms.autostart(cfg.startup)
            if pack_changed:
                cfg.references.clear()
            cfg.save(self.root)
        except (ValueError, OSError) as exc:
            p.status.setText(str(exc))
            return
        self.vision.pause()
        self.interrupt()
        self.jobs.cancel("memory", "probe", "transcribe")
        self.mic.end(False)
        self.jobs.cancel("self_check")
        p.self_check.setText("Самопроверка")
        p.check_result.setText("Самопроверка не использует экран и не воспроизводит звук.")
        reset_voice = any(
            getattr(self.cfg, key) != getattr(cfg, key)
            for key in (
                "pack",
                "profile",
                "voice",
                "allow_cpu",
                "cpu_engine",
                "cpu_python",
                "gpu_model",
                "gpu_python",
                "references",
            )
        )
        self.purge()
        memory_changed = cfg.memory != self.cfg.memory
        if memory_changed:
            self.save_bonds()
        self.cfg = cfg
        if memory_changed:
            self.load_minds()
            self.show_minds()
        status = "Настройки сохранены. Обзор экрана включается отдельно."
        if p.secret.text().strip():
            if not self.secrets.set(cfg.cloud_url, p.secret.text().strip()):
                status = "Настройки сохранены. Ключ доступен только до выхода."
            p.secret.clear()
        if pack_changed:
            self.pack = Pack(cfg.pack)
            self.recordings = Recordings(self.pack)
            p.pack_changed(self.pack, cfg)
        p.voice_status(self.pack, cfg)
        self.configure()
        self.links.configure(cfg, not self.smoke)
        if reset_voice:
            self.reload_voices()
        self.plan.reset(time.monotonic(), cfg, self.minds)
        p.status.setText(status)
        self.stats()

    def install_voice(self, archive):
        p = self.panel
        if not self.ask(
            "Голоса CPU",
            f"Проверить и распаковать архив в {self.root / 'voice_engine'}? Потребуется около 1,3 ГБ. Разрешение на запуск движка задаётся отдельно.",
        ):
            return
        p.import_zip.setEnabled(False)
        p.status.setText("Проверка и распаковка архива…")

        def finish(path, error):
            p.import_zip.setEnabled(True)
            if error:
                p.status.setText(str(error))
                return
            p.controls["cpu_engine"].setText(str(path))
            p.controls["cpu_python"].clear()
            p.status.setText("Пакет распакован. Разрешите синтез CPU и нажмите «Применить».")

        self.jobs.start("addon", asyncio.to_thread(addon.install, Path(archive), self.root), finish)

    def forget_key(self, *_):
        url = self.panel.controls["cloud_url"].text().strip()
        self.panel.secret.clear()
        stored = self.secrets.set(url, "")
        self.panel.status.setText(
            "Ключ удалён." if stored else "Ключ забыт в этой сессии. Системное хранилище недоступно."
        )

    def network_changed(self) -> None:
        if self.closed:
            return
        c = self.cfg
        if not c.cloud:
            self.panel.connection.setText(
                "Автономно"
                if not c.local_model or self.links.unavailable(c.local_url, c.local_model)
                else "Локальный ИИ"
            )
        if self.vision.active and self.vision_safe():
            waiting = self.links.unavailable(c.vision_url, c.vision_model)
            if waiting != self.vision_waiting:
                if waiting:
                    self.jobs.cancel("vision")
                self.vision_waiting = waiting
                self.vision.previous = b""
                self.reactions.failures = 0
                state = (
                    "Ожидание сервера"
                    if waiting
                    else ("Обзор" if c.vision_auto and c.mode == "normal" else "По запросу")
                )
                self.indicator.setText(f"●  {state}  ·  Пауза")
                self.indicator.adjustSize()
                area = (self.vision.screen or QGuiApplication.primaryScreen()).availableGeometry()
                self.indicator.move(area.right() - self.indicator.width() - 16, area.top() + 12)
                self.panel.vision_info.setText(
                    "Нет связи. Снимки приостановлены."
                    if waiting
                    else "Связь восстановлена. Разрешение на обзор действует."
                )
        if not self.links.pending and self.panel.status.text() == "Проверяю локальные модели…":
            self.panel.status.setText("Проверка завершена. Подробности в разделе «Диагностика».")
        self.stats()

    def warm_voices(self):
        if self.closed or not self.voices.resident(self.cfg):
            return

        def ready(_, error):
            if error:
                self.last_voice = "Прогрев не завершён · проверьте настройки CPU"
            self.stats()

        self.jobs.start("warm", self.voices.warm(self.pack, copy.deepcopy(self.cfg)), ready)

    def reload_voices(self):
        self.jobs.cancel("warm")
        self.jobs.start(
            "unload", self.voices.close(), lambda *_: self.warm_voices() if not self.smoke else None
        )

    def self_check(self):
        p = self.panel
        if "self_check" in self.jobs.jobs:
            self.jobs.cancel("self_check")
            p.self_check.setText("Самопроверка")
            p.check_result.setText("Проверка остановлена.")
            return
        cfg, pack = copy.deepcopy(self.cfg), self.pack
        sample = vision_test_image() if cfg.vision_model else None
        p.self_check.setText("Остановить проверку")
        p.check_result.setText("Проверяю движение, голоса и локальные модели без доступа к экрану…")
        self.links.check(force=True)

        async def run():
            from .ledges import Window, ledges
            from .motion import Area
            from .routes import Trail

            area = Area(0, 0, 1800, 1000)
            edges = ledges([Window(1, 900, 400, 1700, 800)], [area], 160)
            t = Trail((80, 920), 160, area, edges)
            target = next(e for e in edges if e.side == "top").at(1450)
            t.arrive(target)
            result = t.sample(t.time, edges)
            checks = ["Движение · " + ("готово" if result and result[1] == target else "ошибка")]
            for who in NAMES:
                if cfg.voice == "off":
                    msg = "звук отключён"
                elif cfg.voice == "cpu" and not cfg.allow_cpu:
                    msg = "CPU не разрешён"
                else:
                    sound = await self.voices.render(
                        response(who, "preview"), pack, cfg, preview=True, private=True
                    )
                    msg = sound.source + (" · готово" if sound.wav else "")
                checks.append(NAMES[who] + " · " + msg)
            if cfg.local_model and not cfg.cloud:
                try:
                    api = self.links.provider(cfg.local_url, cfg.local_model)
                    await api.reply(
                        "neuro",
                        prompt("neuro", "Be friendly.", None, "Приветствие", []),
                        [],
                        "Привет",
                        lambda *_: None,
                    )
                    checks.append("Чат · готов")
                except Exception:
                    checks.append("Чат · нет корректного ответа")
            if sample:
                try:
                    api = self.links.provider(
                        cfg.vision_url, cfg.vision_model, vision_timeout=cfg.vision_timeout
                    )
                    ok = await api.test_vision(*sample)
                    checks.append("Зрение · " + ("цвета распознаны" if ok else "цвета не совпали"))
                except Exception:
                    checks.append("Зрение · нет ответа")
            return "\n".join(checks)

        def finish(text, error):
            p.self_check.setText("Самопроверка")
            p.check_result.setText(text or "Проверка не завершена.")
            self.stats()

        self.jobs.start("self_check", run(), finish)

    def reconnect(self):
        self.links.check(force=True)
        self.panel.status.setText(
            "Проверяю локальные модели…" if self.links.pending else "Выберите локальную модель."
        )
        self.stats()

    def probe(self, kind: str):
        p = self.panel
        value = p.controls[kind + "_url"].text().strip()
        try:
            url = endpoint(value, kind == "cloud")
            if kind == "cloud" and not p.controls["cloud"].isChecked():
                raise ValueError("Сначала выберите облачный режим.")
            key = (p.secret.text().strip() or self.secrets.get(value)) if kind == "cloud" else ""
            provider = self.links.provider(url, "", key=key, cloud=kind == "cloud")
        except ValueError as exc:
            p.status.setText(str(exc))
            return
        p.status.setText("Запрашиваю список моделей…")

        def found(models, error):
            if error or not models:
                p.status.setText(
                    "Список недоступен. Проверьте адрес и сервер. Имя модели можно ввести вручную."
                )
                return
            w = p.controls[kind + "_model"]
            old = w.currentText()
            w.clear()
            w.addItems(models)
            if old in models:
                w.setCurrentText(old)
            elif old:
                w.setEditText(old)
                p.status.setText("Выбранной модели нет в списке. Её имя сохранено.")
                return
            elif len(models) == 1:
                w.setCurrentIndex(0)
            p.status.setText(f"Моделей на сервере — {len(models)}. Выберите модель и нажмите «Применить».")

        self.jobs.start("probe", provider.models(), found)

    def animate(self):
        now = time.monotonic()
        dt = min(0.08, now - self.last)
        self.last = now
        self.frames += 1
        if now - self.frame_start >= 1:
            self.frame_rate = self.frames / (now - self.frame_start)
            self.frames = 0
            self.frame_start = now
        self.habitat.poll(now)
        if not self.performance.active:
            self.performance.live.watch(now)
        if self.performance.active:
            self.performance.advance(now, dt)
            return
        for k, pet in self.pets.items():
            if not self.habitat.advance(k, now, dt):
                pet.tick(now, dt, self.minds[k], self.pets[other(k)], self.performance.paused)

    def load_minds(self) -> None:
        self.minds = {k: Mind(*self.memory.bond(k)) if self.cfg.memory else Mind() for k in NAMES}

    def save_bonds(self) -> None:
        if self.cfg.memory:
            for who, mind in self.minds.items():
                self.memory.save_bond(who, mind.affinity, mind.sister)

    def show_minds(self) -> None:
        asleep = {k for k, pet in self.pets.items() if pet.mode in ("sleep", "asleep")}
        self.panel.show_minds(self.minds, asleep, self.cfg.memory)

    def reset_bonds(self) -> None:
        if self.ask(
            "Сбросить отношения",
            "Вернуть обеим сёстрам начальное настроение и близость? Сохранённые факты останутся.",
        ):
            self.interrupt()
            self.memory.reset_bonds()
            self.load_minds()
            self.plan.last_lead = None
            self.plan.last_style = ""
            self.plan.reset(time.monotonic(), self.cfg, self.minds)
            self.show_minds()
            self.panel.status.setText("Отношения сброшены.")

    def stats(self):
        c = self.cfg
        roofs = sum(e.side == "top" and e.span >= self.habitat.size for e in self.habitat.edges)
        windows = (
            (f"мест для двоих · {roofs}" if self.habitat.native else "нужна Windows 11")
            if c.windows
            else "выключены"
        )
        action = self.performance.title if self.performance.active else ""
        poses = {
            "perch": "прогулка",
            "hang": "вниз головой",
            "wall": "подъём",
            "roam": "пробежка",
            "rest": "отдых",
            "perimeter": "по краю экрана",
            "landing": "посадка",
            "hop": "прыжок",
        }
        activities = [
            NAMES[k]
            + " · "
            + (
                action
                or (
                    poses.get(self.habitat.singles[k].kind, "движение")
                    if k in self.habitat.singles
                    else "на окне"
                    if k in self.habitat.rides
                    else "говорит"
                    if p.speaking
                    else "отдыхает"
                )
            )
            for k, p in self.pets.items()
        ]
        proc = self.voices.process
        engine = "не загружен"
        ready = set()
        if proc and proc.returncode is None and (identity := self.voices.identity):
            ready = self.voices.loaded_voices.copy()
            engine = identity[1].upper()
            try:
                engine += f" · {psutil.Process(proc.pid).memory_info().rss / 1048576:.0f} МБ"
            except psutil.Error:
                pass
        status = "загрузка" if "warm" in self.jobs.jobs else "по запросу"
        voice_state = "    ".join(
            name + " · " + ("готов" if k in ready else status) for k, name in NAMES.items()
        )
        lines = [
            "Локальный чат    " + self.links.describe(c.local_url, c.local_model),
            "Модель зрения    " + self.links.describe(c.vision_url, c.vision_model),
            f"Отрисовка    {self.frame_rate:.0f} кадров/с",
            "    ".join(activities),
            f"Площадки на окнах    {windows}",
            f"Чат    {c.chat[1] or 'локальные реплики'}",
            f"Последний ответ    {self.last_ai}",
            f"Озвучка    {self.last_voice}",
            f"Движок    {engine}    {voice_state}",
            f"Очередь · {self.speech.queue_ms} мс    Подготовка · {self.speech.render_ms} мс    Старт · {self.speech.start_ms} мс",
            f"Последний вывод    {self.speech.output_name or 'нет звука'}",
            f"Зрение    {self.panel.vision_info.text()}",
            f"Ресурсы    {self.pack.report()}",
            f"Память приложения    {self.process.memory_info().rss / 1048576:.0f} МБ",
            f"CPU процесса    {self.meter.cpu_percent() / max(psutil.cpu_count() or 1, 1):.1f} % системы",
            f"Доступно ОЗУ    {psutil.virtual_memory().available / 1073741824:.1f} ГБ",
        ]
        for k, m in self.minds.items():
            lines.append(NAMES[k] + "    " + m.describe())
        self.panel.stats.setText("\n\n".join(lines))

    def tick(self):
        now = time.monotonic()
        p = self.panel
        self.links.check()
        if "vision_test" in self.jobs.jobs:
            elapsed = int(now - self.vision_started)
            limit = p.controls["vision_timeout"].value()
            p.test_info.setText(f"Проверяю цвета без доступа к экрану · {elapsed} из {limit} с")
        elif "vision" in self.jobs.jobs:
            elapsed = int(now - self.vision_started)
            message = f"Жду ответ модели зрения · {elapsed} из {self.cfg.vision_timeout} с"
            p.vision_info.setText(message)
            if self.vision_manual:
                p.status.setText(message)
        if "tts" in self.jobs.jobs and not self.speaker and now - self.tts_started >= 3:
            self.panel.status.setText(
                f"{self.tts_who} · подготовка голоса · {int(now - self.tts_started)} с. "
                "Первый запуск CPU может занять до 3 минут."
            )
        for k, pet in self.pets.items():
            self.minds[k].tick(1, pet.mode in ("sleep", "asleep"))
        self.show_minds()
        if self.vision.active and (not self.vision.valid() or platforms.locked()):
            self.vision.pause()
        if self.panel.stack.currentIndex() == 6:
            self.stats()
        idle = platforms.idle_seconds()
        returned = idle < 4 and self.last_idle >= 300
        self.last_idle = idle
        self.performance.live.blocked = platforms.locked()
        if (self.performance.active or "scene_variant" in self.jobs.jobs) and (
            idle >= 300 or self.performance.live.blocked
        ):
            self.performance.stop()
        if (
            self.cfg.mode != "normal"
            or self.performance.paused
            or idle >= 300
            or self.busy
            or "vision_test" in self.jobs.jobs
            or self.panel.entry.text()
            or self.mic.source
            or any(p.drag or p.pin is not None for p in self.pets.values())
            or self.performance.live.blocked
        ):
            return
        asleep = any(p.mode in ("sleep", "asleep") for p in self.pets.values())
        if returned and not asleep:
            self.scope = "both"
            self.say_event(self.recordings.event(random.choice(list(NAMES)), "back"))
        elif now >= self.plan.due and not asleep:
            if self.habitat.singles:
                return
            if self.cfg.activities and not self.revisit and not wayland():
                pair = self.performance
                pair.slot = (pair.slot + 1) % 3
                if pair.slot and pair.automatic():
                    return
            self.discuss("", automatic=True)
        else:
            self.habitat.start_due(now)

    @property
    def history(self) -> list[dict[str, str]]:
        return self.histories[self.scope]

    @property
    def busy(self):
        return (
            self.performance.active
            or self.pending
            or self.speaker
            or self.prepared
            or self.selecting_area
            or "vision" in self.jobs.jobs
            or "self_check" in self.jobs.jobs
            or "transcribe" in self.jobs.jobs
        )

    def level(self, value):
        if self.speaker:
            self.pets[self.speaker].level = value

    def cancel_turn(self):
        self.performance.stop()
        self.habitat.cancel()
        if "vision" in self.jobs.jobs:
            self.vision.previous = b""
            self.panel.vision_info.setText("Анализ прерван. Обзор остаётся включённым.")
        if "self_check" in self.jobs.jobs:
            self.self_check()
        self.jobs.cancel("chat", "tts", "vision", "transcribe")
        self.plan.reset(time.monotonic(), self.cfg, self.minds)
        self.pending = False
        self.prepared = None
        self.end_private()
        self.previewing = False
        self.panel.turn_info.clear()
        self.speech.stop()
        self.speaker = None
        self.panel.partial.hide()
        for p in self.pets.values():
            p.silent()

    def interrupt(self):
        self.cancel_turn()
        self.panel.status.setText("Разговор остановлен.")

    def pause_pair(self, paused: bool):
        self.cancel_turn()
        self.performance.paused = paused
        self.habitat.reset()
        self.panel.pause_pair.setChecked(paused)
        self.panel.pause_pair.setText("Продолжить" if paused else "Пауза")
        self.pause_action.setChecked(paused)
        if paused:
            for pet in self.pets.values():
                pet.action("idle")
        self.panel.status.setText(
            "Самостоятельные действия на паузе. Чат доступен." if paused else "Пауза снята."
        )

    def quiet(self, checked):
        self.interrupt()
        self.vision.pause()
        self.cfg.mode = "silent" if checked else "normal"
        self.panel.controls["mode"].setCurrentIndex(self.panel.controls["mode"].findData(self.cfg.mode))
        self.configure()
        self.panel.status.setText("Только ответы в чате." if checked else "Снова можно разговаривать.")

    def react(self, who, event):
        self.habitat.cancel(who)
        if event == "drag" and not self.performance.paused and self.cfg.mode in ("normal", "work"):
            self.habitat.drop(who)
        if event == "open":
            self.performance.stop()
            self.panel.open_chat(who)
            return
        if not self.performance.live.reacting:
            self.performance.stop()
        self.minds[who].event(event)
        self.show_minds()
        if event == "pet" and not self.pets[who].speaking:
            pet = self.pets[who]
            pet.action("sit_blush" if pet.mode in ("sit", "sit_blush", "look") else "blush", 1.1, "happy")
        self.performance.live.react(who, event, time.monotonic())

    def purge(self):
        self.jobs.cancel("memory")
        self.performance.endings.clear()
        self.remember.stop()
        self.to_remember.clear()
        for history in self.histories.values():
            history.clear()
        self.topic = ""
        self.revisit = False

    def clear_chat(self):
        self.interrupt()
        self.purge()
        self.panel.chat.clear()
        self.panel.status.setText("История этой сессии очищена.")

    def refresh_memory(self):
        self.interrupt()
        self.purge()
        self.panel.show_memory(self.memory.all())
        self.jobs.loop.call_soon_threadsafe(self.voices.cache.clear)

    def edit(self, idx):
        fact = next((r for r in self.memory.all() if r["id"] == idx), None)
        if fact:
            result = self.panel.edit_fact(fact)
            if result:
                try:
                    self.memory.edit(idx, *result)
                except (ValueError, sqlite3.IntegrityError):
                    self.panel.status.setText("Проверьте текст. Запись недопустима или уже есть.")
                    return
                self.refresh_memory()
                self.panel.status.setText("Воспоминание обновлено.")

    def remove(self, idx):
        self.memory.remove(idx)
        self.refresh_memory()

    def forget_all(self):
        if self.ask("Память", "Удалить все сохранённые факты и события?"):
            self.remove(None)

    def extract(self):
        if not self.cfg.memory or not self.cfg.local_model or not self.to_remember:
            return
        if self.links.unavailable(self.cfg.local_url, self.cfg.local_model):
            self.to_remember.clear()
            return
        if self.busy or "memory" in self.jobs.jobs:
            self.remember.start(5000)
            return
        # A single extraction request must never mix personal and shared messages.
        self.jobs.cancel("scene_variant")
        owner = self.to_remember[0][0]
        rows = [text for scope, text in self.to_remember if scope == owner]
        revision = self.memory.revision

        api = self.links.provider(self.cfg.local_url, self.cfg.local_model)

        def saved(facts, error):
            self.links.report(api, error)
            self.to_remember = [item for item in self.to_remember if item[0] != owner]
            if not error and self.memory.revision == revision and self.cfg.memory:
                for kind, text in facts:
                    self.memory.add(owner, kind, text)
                self.panel.show_memory(self.memory.all())
            if self.to_remember:
                self.remember.start(500)

        self.jobs.start("memory", api.extract(rows), saved)

    def command(self, text, who, selected):
        s = ALIASES.sub("", text).strip()
        key = normalize(s)
        if key in ("пауза", "продолжайте", "продолжить", "снять паузу"):
            self.pause_pair(key == "пауза")
            return True
        if key in WINDOW_COMMANDS:
            kind = WINDOW_COMMANDS[key]
            if kind in ("off", "on", "down"):
                if kind != "down":
                    self.cfg.windows = kind == "on"
                    self.panel.controls["windows"].setChecked(self.cfg.windows)
                    self.habitat.reset()
                    self.cfg.save(self.root)
                if kind != "on" and not self.performance.paused:
                    for k in NAMES:
                        self.habitat.drop(k, floor=True)
                self.panel.status.setText(
                    {
                        "off": "Площадки на окнах выключены.",
                        "on": "Площадки на окнах включены.",
                        "down": "Спускаемся на пол.",
                    }[kind]
                )
            else:
                self.performance.start(kind, selected if selected in NAMES else "")
            return True
        if key in PLAY_COMMANDS:
            self.performance.live.start(PLAY_COMMANDS[key], time.monotonic())
            return True
        if key in COMMANDS:
            self.performance.start(COMMANDS[key])
            return True
        if key in ("тише", "тихо", "помолчи", "тишина", "quiet", "можно говорить", "говори", "unmute"):
            self.quiet(key not in ("можно говорить", "говори", "unmute"))
            if self.cfg.mode == "normal":
                self.say_event(self.recordings.event(who, "okay"))
            return True
        actions = {
            "прыгни": "jump",
            "jump": "jump",
            "сядь": "sit",
            "sit": "sit",
            "спать": "sleep",
            "sleep": "sleep",
            "подмигни": "wink",
            "подмигните": "wink",
            "помаши": "wave",
            "помашите": "wave",
            "иди": "walk",
            "walk": "walk",
        }
        if key in actions:
            action = actions[key]
            line = self.recordings.event(who, action if action in ("jump", "sit", "sleep") else "okay")
            for k in NAMES if selected == "both" else (who,):
                if action in ("jump", "walk"):
                    self.habitat.cancel(k, detach=True)
                self.pets[k].action(actions[key], 5)
            self.say_event(Line(who, line.en, line.ru, "happy", actions[key]))
            return True
        if DISCUSSION.match(s):
            self.discuss(s)
            return True
        if key in ("забудь всё", "забудь все", "forget all"):
            self.forget_all()
            return True
        match = re.match(r"^(запомни|remember|забудь|forget)[\s,:]+(.+)", s, re.I)
        if not match:
            return False
        if not self.cfg.memory:
            self.panel.status.setText("Память отключена.")
            return True
        data = match[2]
        if match[1].lower() in ("запомни", "remember"):
            ok = self.memory.add(selected, "fact", data)
            self.panel.status.setText("Запомнила." if ok else "Уже известно или содержит личные реквизиты.")
            self.panel.show_memory(self.memory.all())
            if ok:
                self.say_event(self.recordings.event(who, "okay"))
        else:
            search = normalize(data)
            matches = [
                r
                for r in self.memory.all()
                if search
                and search in r["norm"]
                and (selected == "both" or r["owner"] in (selected, "both"))
            ]
            if len(matches) == 1:
                self.remove(matches[0]["id"])
                self.panel.status.setText("Запись удалена.")
            else:
                self.panel.select(4)
                self.panel.status.setText("Выберите запись для удаления.")
        return True

    def submit(self, text: str, target: str):
        text = text.strip()
        selected = recipient(text, target)
        content = ALIASES.sub("", text).strip()
        request, discussion = DISCUSSION.subn("", content)
        question = screen_question(request)
        if question is not None:
            self.performance.stop()
            self.look(recipient(request, selected), question)
            return
        continuing = (
            self.plan.last_spoken
            and not self.plan.pair
            and not self.offline_scene
            and selected == "both"
            and not discussion
            and not self.cfg.cloud
            and self.cfg.pair_replies
            and self.cfg.mode == "normal"
            and not SENSITIVE.search(text)
        )
        previous, style = self.plan.last_spoken, self.plan.style
        self.cancel_turn()
        self.jobs.cancel("memory")
        if discussion:
            selected = "both"
        self.scope = selected
        self.panel.message("user", text, scope=selected)
        who = selected if selected in NAMES else other(previous if continuing else self.last_owner)
        self.last_owner = who
        if self.command(text, who, selected):
            return
        thanks = normalize(content) in (
            "спасибо",
            "спасибо тебе",
            "большое спасибо",
            "спасибо большое",
            "thanks",
            "thank you",
        )
        self.minds[who].event("thanks" if thanks else "user")
        self.show_minds()
        safe = not SENSITIVE.search(text)
        if (
            self.cfg.memory
            and self.cfg.local_model
            and safe
            and content
            and not thanks
            and not self.links.unavailable(self.cfg.local_url, self.cfg.local_model)
        ):
            self.to_remember = (self.to_remember + [(selected, content)])[-8:]
            self.remember.start(12000)
        kind = (
            "hello"
            if re.search(r"\b(привет|hello|hi|здравствуй)\b", text, re.I)
            else random.choice(["again", "default"])
        )
        if selected == "both":
            self.revisit = safe and not thanks and kind != "hello"
            if (
                self.cfg.pair_replies
                and self.cfg.mode == "normal"
                and not self.cfg.cloud
                and safe
                and (self.cfg.local_model or kind == "hello")
            ):
                self.plan.join(who, style if continuing else "banter")
                self.offline_scene = not self.cfg.local_model
                self.topic = text[:160]
        event = "Ответь пользователю от своего лица."
        if continuing:
            event = "Человек вступил в ваш разговор. Ответь ему по существу и свяжи его мысль с последней репликой сестры."
        fallback = response(who, "thanks") if thanks else self.recordings.event(who, kind)
        self.prepare(fallback, text, event, user=True)

    def say_event(self, line):
        self.jobs.cancel("scene_variant")
        self.plan.reset(time.monotonic(), self.cfg, self.minds)
        self.synth(line)

    def discuss(self, topic: str, automatic=False):
        self.jobs.cancel("scene_variant")
        self.scope = "both"
        self.offline_scene = not self.cfg.chat[1] or (
            not self.cfg.cloud and self.links.unavailable(*self.cfg.chat)
        )
        requested = "auto" if automatic else self.panel.discussion_style.currentData()
        style = choose_style(self.minds, self.plan.last_style) if requested == "auto" else requested
        first = self.plan.lead(self.minds, style)
        if automatic:
            if self.revisit and self.history:
                topic = "Вернись к последнему общему разговору с человеком. Предложи сестре новый поворот этой темы."
            else:
                topic = self.plan.fresh_topic(style)
            self.revisit = False
        elif normalize(topic) in ("поговорите", "поговорите вдвоём", "обсудите", "discuss"):
            topic = self.plan.fresh_topic(style)
        else:
            self.revisit = False
        self.plan.start(
            self.recordings.scenes if self.offline_scene else None, first, style, offline=self.offline_scene
        )
        self.topic = topic[:160]
        self.next_turn()

    def next_turn(self):
        line = self.plan.next()
        if not line:
            return
        if self.offline_scene:
            if self.plan.pair:
                line = self.recordings.event(line.who, "hello")
            self.synth(line)
        else:
            if self.plan.pair:
                query = "Добавь свою реплику к ответу сестры на сообщение человека."
                event = self.plan.instruction()
            else:
                subject = DISCUSSION.sub("", self.topic)
                query = self.plan.dialogue_query(subject, line.who)
                event = (
                    "Сейчас вы беседуете вдвоём. Обращайся к сестре на ты, без имён и пересказа её реплики."
                )
            self.prepare(line, query, event)

    def partial(self, seq, text):
        if (
            self.jobs.current("chat", seq)
            and not self.speaker
            and (self.cfg.voice == "off" or self.cfg.mode in ("silent", "game"))
        ):
            self.panel.partial.setText(text)
            self.panel.partial.setVisible(bool(text))

    def prepare(self, fallback: Line, query: str, event: str, user=False):
        self.pending = True
        self.jobs.cancel("memory")
        cfg = self.cfg
        url, model = cfg.chat
        who = fallback.who
        started = time.monotonic()

        def received(line, error):
            if provider:
                self.links.report(provider, error)
            self.panel.partial.hide()
            self.last_ai = (
                f"{time.monotonic() - started:.1f} с"
                if line
                else ("Реплики" if not provider else "Реплики · " + type(error).__name__)
            )
            self.panel.connection.setText(
                ("Облако" if cfg.cloud else "Локальный ИИ") if line else "Автономно"
            )
            if user:
                if line or not model:
                    self.history.append({"role": "user", "content": query})
                elif not cfg.cloud:
                    self.to_remember.clear()
                    self.revisit = False
                if model and not line and self.plan.pair:
                    self.plan.reset(time.monotonic(), cfg, self.minds)
            if not line and not user:
                if self.plan.index > 1:
                    # Preserve the topic and let the current utterance finish on its own.
                    self.pending = False
                    self.plan.reset(time.monotonic(), cfg, self.minds)
                    self.panel.turn_info.clear()
                    self.panel.status.setText("Модель недоступна. Беседа приостановлена.")
                    return
                self.offline_scene = True
                self.plan.start(self.recordings.scenes, self.plan.first, self.plan.style, offline=True)
                line = self.plan.next()
            elif (
                line
                and not user
                and self.plan.index > 1
                and any(
                    item["role"] == "assistant"
                    and normalize(item["content"].partition(": ")[2]) == normalize(line.ru)
                    for item in self.history[-3:]
                )
            ):
                self.pending = False
                self.plan.reset(time.monotonic(), cfg, self.minds)
                self.panel.turn_info.clear()
                self.panel.status.setText("Беседа завершена без повтора.")
                return
            self.synth(line or fallback)

        provider = None
        if not model or (not cfg.cloud and self.links.unavailable(url, model)):
            received(None, None)
            return
        memory = self.memory.recall(self.scope, query) if cfg.memory and not cfg.cloud else []
        system = prompt(who, cfg.personas[who], None if cfg.cloud else self.minds[who], event, memory)
        provider = self.links.provider(
            url, model, key=self.secrets.get(url) if cfg.cloud else "", cloud=cfg.cloud
        )
        if not self.speaker:
            self.panel.status.setText(NAMES[who] + " обдумывает ответ…")
        seq = self.jobs.serial + 1
        self.jobs.start(
            "chat",
            provider.reply(
                who, system, self.history[-12:], query, lambda text: self.jobs.preview.emit(seq, text)
            ),
            received,
        )

    def synth(self, line: Line, preview="", cfg=None):
        self.pending = True
        cfg = copy.deepcopy(cfg or self.cfg)
        private = self.private
        if preview in ("cpu", "gpu"):
            cfg.voice = preview
        elif not preview and (cfg.mode in ("silent", "game") or (private and not cfg.vision_voice)):
            cfg.voice = "off"
        elif not preview and cfg.profile == "eco" and cfg.voice == "gpu":
            cfg.voice = "cpu"
        start = time.monotonic()
        self.tts_started = start
        self.tts_who = NAMES[line.who]

        async def make():
            if preview == "clip":
                ref = self.pack.reference(line.who, cfg.references.get(line.who, ""))
                return await recording(ref.path, "Образец") if ref else Audio(source="Нет образца")
            return await self.voices.render(line, self.pack, cfg, bool(preview), private)

        def ready(sound, error):
            self.pending = False
            if preview == "gpu" and self.voices.resident(self.cfg) and not self.smoke:
                self.warm_voices()
            sound = sound or Audio(source="Текст · " + type(error).__name__)
            self.last_voice = f"{sound.source} · {time.monotonic() - start:.1f} с"
            self.prepared = (line, sound)
            if not self.speaker:
                self.resume()

        if not self.speaker:
            self.panel.status.setText(NAMES[line.who] + " · подготовка реплики…")
        self.jobs.start("tts", make(), ready)

    def playback_error(self, message):
        self.last_voice = message
        self.panel.status.setText(message)

    def draft_changed(self, text: str):
        if not text.strip() and self.prepared:
            # Sending clears the field before submit() cancels the previous turn.
            QTimer.singleShot(0, self.resume)

    def resume(self):
        if self.closed or self.speaker or not self.prepared:
            return
        if self.plan.total and self.plan.index > 1 and self.panel.entry.text().strip():
            self.panel.status.setText("Пауза, пока вы печатаете. Отправьте сообщение или очистите поле.")
            return
        self.present()

    def present(self):
        if self.private and not self.vision_safe():
            return
        line, sound = self.prepared
        self.prepared = None
        who = line.who
        self.speaker = who
        if self.plan.total:
            self.plan.shown(who, self.minds)
            self.show_minds()
            label = NAMES[who] if self.plan.pair else STYLES[self.plan.style]
            self.panel.turn_info.setText(f"{label} · {self.plan.index} из {self.plan.total}")
            line = expressive(line, self.minds[who], self.plan.style)
        display = line.ru + ("\n" + line.en if self.cfg.language_en and line.en else "")

        def display_line():
            if self.private and not self.vision_safe():
                return
            if not self.previewing:
                if not self.private:
                    self.history.append({"role": "assistant", "content": f"{NAMES[who]}: {line.ru}"})
                    del self.history[:-12]
                    self.panel.message(who, line.ru, line.en if self.cfg.language_en else "")
                if self.cfg.mode not in ("silent", "game"):
                    pet = self.pets[who]
                    pet.action(line.action, max(2.2, sound.ms / 1000), line.emotion)
                    pet.say(display)
                    if self.plan.total or self.private:
                        partner = self.pets[other(who)]
                        pet.face(partner)
                        partner.listen(pet, max(2.3, sound.ms / 1000), self.minds[other(who)])
            if self.plan.index < self.plan.total and not self.previewing:
                self.next_turn()

        self.panel.status.setText(" · ".join([NAMES[who], self.last_voice]))
        if not sound.wav and not sound.file:
            duration = 600 if self.previewing else min(9500, max(2300, len(line.ru) * 65))
            sound = Audio(ms=duration)
        self.speech.play(sound, self.cfg, who, display_line)
        if self.speech.output_name and not self.speech.error:
            volume = self.cfg.volumes[who]
            self.panel.status.setText(
                f"{NAMES[who]} · {self.last_voice} · {self.speech.output_name} · {volume}%"
            )

    def end_private(self):
        if self.private:
            self.speech.audio = Audio()
            self.private = False

    def after_line(self):
        if self.speaker:
            self.pets[self.speaker].silent()
        self.speaker = None
        if self.performance.active:
            return
        self.previewing = False
        self.end_private()
        if self.prepared:
            self.resume()
        elif not self.pending:
            self.panel.turn_info.clear()
            self.plan.reset(time.monotonic(), self.cfg, self.minds)
            if self.to_remember:
                self.remember.start(10000)
        else:
            self.panel.status.setText("Следующая реплика готовится…")

    def preview(self, who, mode):
        self.cancel_turn()
        cfg = copy.deepcopy(self.cfg)
        cfg.references[who] = self.panel.controls["references." + who].currentData()
        self.previewing = True
        self.synth(response(who, "preview"), mode, cfg)

    def record(self, down):
        if down:
            self.cancel_turn()
            self.panel.status.setText("Микрофон включён. Отпустите кнопку, чтобы распознать речь.")
            self.mic.start()
        else:
            self.mic.end()

    def transcribe(self, wav):
        self.panel.status.setText("Локальное распознавание…")

        def ready(text, error):
            if text:
                self.submit(text, self.panel.target.currentData())
            else:
                self.panel.status.setText("Нет расшифровки. Проверьте локальный сервер распознавания.")

        self.jobs.start(
            "transcribe", self.links.provider(self.cfg.stt_url, self.cfg.stt_model).transcribe(wav), ready
        )

    def vision_options_changed(self, *_):
        if self.vision.active:
            self.vision.pause()
        if "vision_test" in self.jobs.jobs and self.sender() in (
            self.panel.controls["vision_url"],
            self.panel.controls["vision_model"],
            self.panel.controls["vision_timeout"],
        ):
            self.cancel_vision_test()

    def masked_windows(self):
        return [
            w.frameGeometry()
            for w in QApplication.topLevelWidgets()
            if w.isVisible() and not w.isMinimized()
        ]

    def choose_area(self):
        self.performance.stop()
        self.vision.pause()
        p = self.panel
        identifier = p.controls["monitor"].currentData()
        screens = [s for s in QGuiApplication.screens() if screen_id(s) == identifier]
        if wayland() or len(screens) != 1:
            p.status.setText("Выберите доступный монитор.")
            return
        screen = screens[0]
        geometry = screen.geometry()
        scale = screen.devicePixelRatio()
        picker = AreaPicker(screen)
        self.selecting_area = True
        p.hide()
        try:
            if not picker.exec():
                return
            if (
                screen not in QGuiApplication.screens()
                or screen.geometry() != geometry
                or scale != screen.devicePixelRatio()
                or picker.geometry() != geometry
                or identifier != p.controls["monitor"].currentData()
            ):
                p.status.setText("Расположение монитора изменилось. Повторите выбор.")
                return
            p.set_area(
                {
                    "monitor": identifier,
                    "size": [geometry.width(), geometry.height()],
                    "scale": scale,
                    "box": list(picker.selection.getRect()),
                }
            )
            p.status.setText("Область выбрана. Нажмите «Применить». Доступ пока выключен.")
        finally:
            picker.deleteLater()
            self.selecting_area = False
            if not self.closed:
                p.show()
                p.raise_()
                p.activateWindow()

    def cancel_vision_test(self) -> None:
        self.jobs.cancel("vision_test")
        self.panel.test_sight.setText("Проверить зрение")
        self.panel.test_info.setText("Проверка остановлена. Экран не использовался.")

    def test_vision(self) -> None:
        self.performance.stop()
        if "vision_test" in self.jobs.jobs:
            self.cancel_vision_test()
            return
        self.vision.pause()
        p = self.panel
        model = p.controls["vision_model"].currentText().strip()
        timeout = p.controls["vision_timeout"].value()
        try:
            if not model:
                raise ValueError("Сначала выберите модель.")
            client = self.links.provider(p.controls["vision_url"].text(), model, vision_timeout=timeout)
        except ValueError as exc:
            p.test_info.setText(str(exc))
            self.vision_checked.emit(False)
            return
        self.vision_started = time.monotonic()
        p.test_sight.setText("Остановить проверку")
        p.test_info.setText("Проверяю распознавание цветов без доступа к экрану…")

        def finish(ok, error):
            if (client.base, client.model) == (endpoint(self.cfg.vision_url), self.cfg.vision_model):
                self.links.report(client, error)
            p.test_sight.setText("Проверить зрение")
            elapsed = time.monotonic() - self.vision_started
            if error:
                p.test_info.setText(vision_error(error, timeout))
            elif ok:
                p.test_info.setText(
                    f"Все четыре цвета распознаны за {elapsed:.1f} с. Экран не использовался."
                )
            else:
                p.test_info.setText("Порядок цветов не совпал. Проверьте модель зрения.")
            self.vision_checked.emit(bool(ok) and not error)

        self.jobs.start("vision_test", client.test_vision(*vision_test_image()), finish)

    def toggle_vision(self):
        if self.vision.active:
            self.vision.pause()
            return
        if "vision_test" in self.jobs.jobs:
            self.panel.status.setText("Дождитесь результата проверки зрения или остановите её.")
            return
        c = self.cfg
        if c.profile == "eco" or c.mode in ("game", "silent"):
            self.panel.status.setText("Обзор отключён выбранным режимом.")
            return
        p = self.panel
        if (
            not c.monitor
            or not c.vision_model
            or c.monitor != p.controls["monitor"].currentData()
            or c.vision_area != p.vision_area
            or c.vision_url != p.controls["vision_url"].text().strip()
            or c.vision_model != p.controls["vision_model"].currentText().strip()
            or c.vision_timeout != p.controls["vision_timeout"].value()
            or c.vision_max_edge != p.controls["vision_max_edge"].currentData()
            or c.vision_voice != p.controls["vision_voice"].isChecked()
            or c.vision_auto != p.controls["vision_auto"].isChecked()
            or c.capture_interval != p.controls["capture_interval"].value()
            or c.vision_cooldown != p.controls["vision_cooldown"].value()
        ):
            self.panel.status.setText("Выберите монитор и локальную модель зрения. Нажмите «Применить».")
            self.panel.select(5)
            return
        monitor = self.panel.controls["monitor"].currentText()
        target = "Весь монитор"
        if c.vision_area:
            screens = [s for s in QGuiApplication.screens() if screen_id(s) == c.monitor]
            if wayland() or len(screens) != 1 or region_for(screens[0], c.vision_area).isEmpty():
                p.status.setText("Область недоступна на этом мониторе. Выделите её заново.")
                return
            target = p.area_label.text()
        automatic = c.vision_auto and c.mode == "normal"
        schedule = f"раз в {c.capture_interval} с и по запросу" if automatic else "только по запросу"
        voice = "Питомцы могут говорить вслух." if c.vision_voice else "Комментарии будут без звука."
        masking = (
            "В Wayland системный поток активен до паузы. Модель увидит и окна NeuroPet."
            if wayland()
            else "Окна NeuroPet на снимке будут закрыты."
        )
        if not self.ask(
            "Доступ к монитору",
            f"Разрешить снимки {schedule}?\n\n{monitor}\n{target}\n\nСнимки и вопросы получит модель {c.vision_model} на {c.vision_url}. {masking} {voice} Не показывайте пароли. Кнопка «Пауза» остановит обзор.",
        ):
            return
        if not self.vision.start(
            c.monitor, c.capture_interval, c.vision_area, automatic, c.vision_max_edge
        ):
            self.panel.status.setText("Монитор недоступен. Выберите его заново.")
            return
        from .ui import button

        self.indicator = button(
            "●  Обзор  ·  Пауза" if automatic else "●  По запросу  ·  Пауза", self.vision.pause
        )
        self.indicator.setWindowFlags(
            Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint
        )
        self.indicator.setStyleSheet(
            "background:#8c310e;color:white;font-size:14px;padding:8px 14px;border:2px solid #ffc086;border-radius:6px;"
        )
        a = (self.vision.screen or QGuiApplication.primaryScreen()).availableGeometry()
        self.indicator.adjustSize()
        self.indicator.move(a.right() - self.indicator.width() - 16, a.top() + 12)
        self.indicator.installEventFilter(self)
        self.indicator.show()
        self.panel.arm.setText("Приостановить")
        self.panel.once.setEnabled(True)
        self.panel.vbadge.show()
        self.pause.setEnabled(True)
        self.look_action.setEnabled(True)
        self.panel.vision_info.setText(f"Включено · {monitor} · {schedule}")
        self.panel.status.setText("Обзор включён до паузы или выхода.")
        self.network_changed()

    def eventFilter(self, obj, event):
        if obj is self.indicator and event.type() in (QEvent.Type.Close, QEvent.Type.Hide):
            self.vision.pause()
        return super().eventFilter(obj, event)

    def vision_safe(self) -> bool:
        if (
            not self.vision.valid()
            or not self.indicator
            or not self.indicator.isVisible()
            or self.indicator.isMinimized()
            or platforms.locked()
        ):
            self.vision.pause()
            return False
        return True

    def scheduled_sample(self) -> None:
        """Check model availability before touching the screen. Never queue a frame."""
        if not self.can_sample(False):
            return
        token = self.indicator

        def checked():
            if token is self.indicator and self.vision.active and self.can_sample(False):
                self.vision.automatic()

        self.links.probe(self.cfg.vision_url, time.monotonic(), checked)

    def can_sample(self, force: bool) -> bool:
        if not self.vision_safe() or self.links.unavailable(self.cfg.vision_url, self.cfg.vision_model):
            return False
        return (
            not self.busy
            and not self.mic.source
            and (
                force
                or (
                    self.cfg.mode == "normal"
                    and not self.performance.paused
                    and self.cfg.vision_auto
                    and "memory" not in self.jobs.jobs
                    and self.reactions.ready(time.monotonic(), self.cfg.vision_cooldown)
                    and not self.panel.isActiveWindow()
                    and not self.panel.entry.text()
                    and platforms.idle_seconds() < 300
                )
            )
        )

    def disarmed(self):
        self.vision_waiting = False
        self.jobs.cancel("vision")
        self.reactions.clear()
        if self.private:
            self.cancel_turn()
        if self.indicator:
            self.indicator.hide()
            self.indicator.deleteLater()
            self.indicator = None
        self.panel.arm.setText("Разрешить обзор…")
        self.panel.once.setEnabled(False)
        self.panel.vbadge.hide()
        self.pause.setEnabled(False)
        self.look_action.setEnabled(False)
        self.panel.vision_info.setText("Доступ выключен")
        self.panel.status.setText("Обзор остановлен.")

    def look(self, selected: str = "both", question: str = "") -> None:
        if not self.vision.active:
            self.panel.select(5)
            self.panel.status.setText("Сначала включите обзор выбранного монитора.")
            return
        if self.links.unavailable(self.cfg.vision_url, self.cfg.vision_model):
            self.panel.status.setText("Нет связи с моделью зрения. Снимки приостановлены.")
            return
        if question and SENSITIVE.search(question):
            self.panel.status.setText("Запрос пропущен. Уберите личные данные из вопроса.")
            return
        if not question and "vision" in self.jobs.jobs:
            self.panel.status.setText("Модель уже обрабатывает кадр. Дождитесь ответа или нажмите «Пауза».")
            return
        self.cancel_turn()
        data = self.vision.sample(True)
        if data:
            self.describe(data, selected, question, manual=True)
        elif self.vision.obscured:
            self.panel.status.setText(
                "Область закрыта NeuroPet. Сверните окно и выберите «Посмотри сейчас» в трее."
            )
        elif self.vision.active:
            self.panel.status.setText("Снимок недоступен. Повторите запрос после паузы.")

    def describe(
        self, data: bytes, selected: str = "both", question: str = "", manual: bool = False
    ) -> None:
        if (
            not self.vision_safe()
            or self.links.unavailable(self.cfg.vision_url, self.cfg.vision_model)
            or self.busy
            or self.cfg.mode not in ("normal", "work")
            or self.mic.source
        ):
            return
        who = self.reactions.speaker(selected)
        timeout = self.cfg.vision_timeout
        client = self.links.provider(self.cfg.vision_url, self.cfg.vision_model, vision_timeout=timeout)
        self.vision_started = time.monotonic()
        self.vision_manual = manual
        self.jobs.cancel("memory", "scene_variant")
        if self.to_remember:
            self.remember.start(5000)
        self.panel.vision_info.setText("Локальный анализ…")
        if manual:
            self.panel.status.setText(NAMES[who] + " смотрит на экран…")

        def status(message):
            self.panel.vision_info.setText(message)
            if manual:
                self.panel.status.setText(message)

        def seen(observation, error):
            if not self.vision_safe():
                return
            self.links.report(client, error)
            if self.vision_waiting:
                status("Нет связи с моделью зрения. Снимки приостановлены.")
                return
            if error:
                self.vision.previous = b""
                self.reactions.failures += 1
                message = vision_error(error, timeout)
                if self.reactions.failures >= 3:
                    self.vision.pause()
                    message = "Обзор остановлен после трёх ошибок. " + message
                status(message)
                return
            self.reactions.failures = 0
            if not observation:
                status("Кадр пропущен без комментария.")
                return
            if not manual and (self.panel.entry.text().strip() or platforms.idle_seconds() >= 300):
                self.vision.previous = b""
                status("Обзор включён. Комментарий отложен.")
                return
            if not self.reactions.accept(observation, time.monotonic(), self.cfg.vision_cooldown, manual):
                status("Обзор включён. Похожее занятие уже комментировали.")
                return
            elapsed = time.monotonic() - self.vision_started
            self.panel.vision_info.setText(f"Включено · локальный ответ за {elapsed:.1f} с")
            self.private = True
            self.say_event(observation.line)

        self.jobs.start("vision", client.see(data, who, question), seen)

    def shutdown(self):
        if self.closed:
            return
        self.closed = True
        for timer in (self.animation, self.second, self.remember):
            timer.stop()
        self.panel.closing = True
        self.vision.pause()
        self.mic.end(False)
        self.cancel_turn()
        self.tray.hide()
        self.positions()
        for p in self.pets.values():
            p.hide()
        self.save_bonds()
        self.memory.db.close()

        async def cleanup():
            await asyncio.gather(self.voices.close(), self.links.pool.close())

        self.jobs.close(cleanup())
        self.cfg.save(self.root)
