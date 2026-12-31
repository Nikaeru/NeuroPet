import asyncio
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from PySide6.QtCore import QEventLoop, QPoint, Qt, QTimer
from PySide6.QtGui import QGuiApplication, QImage
from PySide6.QtTest import QTest

from neuropet import platforms
from neuropet.activities import MENU
from neuropet.ai import Provider
from neuropet.assets import Pose
from neuropet.controller import DesktopApp
from neuropet.dialogue import Line
from neuropet.media import screen_id
from neuropet.observation import Observation
from neuropet.speech import Audio
from neuropet.state import Settings


@pytest.fixture
def desktop(qt, tmp_path):
    w = DesktopApp(tmp_path, True)
    qt.processEvents()
    yield w
    w.shutdown()
    w.panel.close()
    qt.processEvents()


def process_for(milliseconds: int):
    # QTest's synchronous wait can block destruction of a Qt multimedia worker on Windows.
    loop = QEventLoop()
    QTimer.singleShot(milliseconds, loop.quit)
    loop.exec()


def wait(condition, timeout=2):
    end = time.monotonic() + timeout
    while not condition() and time.monotonic() < end:
        process_for(20)
    assert condition()


def test_interaction(desktop, qt):
    d = desktop
    p = d.panel
    assert all(pet.isVisible() and not pet.art.isNull() for pet in d.pets.values())
    p.entry.setText("Эвил, привет!")
    QTest.keyClick(p.entry, Qt.Key.Key_Return)
    wait(lambda: d.speaker == "evil")
    assert "О, это ты" in p.chat.toPlainText() or "А, это ты" in p.chat.toPlainText()
    assert d.pets["evil"].bubble.isVisible()
    p.stop.click()
    assert not d.speaker and not d.pets["evil"].bubble.isVisible()
    p.hush.click()
    assert d.cfg.mode == "silent"
    p.hush.click()
    assert d.cfg.mode == "normal"
    d.submit("Нейро, запомни, у меня есть кактус", "both")
    assert d.memory.recall("neuro", "кактус") == ["у меня есть кактус"]
    assert d.memory.recall("evil", "кактус") == []
    d.submit("Нейро, забудь кактус", "both")
    assert not d.memory.all()
    d.submit("обсудите кино", "both")
    wait(lambda: d.speaker == "neuro" and d.prepared)
    d.speech.finish()
    assert d.speaker == "evil"
    d.submit("тише", "both")
    process_for(100)
    assert not d.busy and not d.plan.total
    d.clear_chat()
    assert not p.chat.toPlainText()
    for i in range(7):
        p.tabs.button(i).click()
        assert p.stack.currentIndex() == i
    p.controls["mode"].setCurrentIndex(2)
    p.apply.click()
    assert not d.pets["neuro"].isVisible()
    d.reset_pets()
    assert d.pets["neuro"].isVisible()


def test_cancel_stale_response(desktop, monkeypatch):
    d = desktop
    d.cfg.local_model = "fake"

    async def reply(self, who, system, history, query, progress):
        if query == "one":
            await asyncio.sleep(0.2)
        return Line(who, query, "Ответ " + query)

    monkeypatch.setattr(Provider, "reply", reply)
    d.submit("one", "neuro")
    process_for(20)
    d.submit("two", "evil")
    wait(lambda: d.speaker == "evil")
    process_for(250)
    assert "Ответ two" in d.panel.chat.toPlainText() and "Ответ one" not in d.panel.chat.toPlainText()
    d.remove(None)
    assert not d.history


def test_access_and_cloud_separation(qt, desktop, monkeypatch):
    d = desktop
    d.cfg.cloud = True
    d.cfg.cloud_model = "cloud"
    d.cfg.vision_model = "local-vlm"
    d.panel.controls["vision_model"].setEditText(d.cfg.vision_model)
    d.cfg.monitor = screen_id(QGuiApplication.primaryScreen())
    d.memory.add("both", "fact", "private fact")
    monkeypatch.setattr(d, "ask", lambda *_: True)
    monkeypatch.setattr(platforms, "locked", lambda: False)
    monkeypatch.setattr(platforms, "idle_seconds", lambda: 10)
    seen = []

    async def vision(self, data, who, question):
        assert not self.cloud
        seen.append(data)
        return Observation(Line(who, "Secret frame", "Секрет экрана"), "other")

    async def reply(self, who, system, history, query, progress):
        assert self.cloud and "private fact" not in system
        assert "Секрет" not in str(history)
        return Line(who, "Hello", "Привет")

    monkeypatch.setattr(Provider, "see", vision)
    monkeypatch.setattr(Provider, "reply", reply)
    d.vision.sample()
    assert not seen
    d.toggle_vision()
    assert d.indicator.isVisible() and d.vision.active
    d.vision.frame.emit(b"synthetic")
    wait(lambda: bool(d.speaker))
    assert seen == [b"synthetic"] and not d.history and not d.voices.cache
    assert "Секрет" not in d.panel.chat.toPlainText()
    d.indicator.click()
    assert not d.vision.active and not d.busy
    d.submit("hello", "neuro")
    wait(lambda: d.speaker == "neuro")
    assert d.last_ai.endswith("с")
    d.toggle_vision()
    monkeypatch.setattr(platforms, "locked", lambda: True)
    d.tick()
    assert not d.vision.active and not d.indicator


def test_hidden_indicator_stops_screen_and_work_skips_sampling(desktop, monkeypatch):
    d = desktop
    d.cfg.vision_model = "test"
    d.panel.controls["vision_model"].setEditText(d.cfg.vision_model)
    d.cfg.monitor = screen_id(QGuiApplication.primaryScreen())
    d.cfg.mode = "work"
    monkeypatch.setattr(d, "ask", lambda *_: True)
    monkeypatch.setattr(platforms, "locked", lambda: False)
    d.toggle_vision()
    assert d.vision.active and not d.can_sample(False) and d.can_sample(True)
    d.indicator.close()
    assert not d.vision.active and not d.vision.timer.isActive()


@pytest.fixture
def sight(desktop, monkeypatch):
    d = desktop
    d.clear_chat()
    d.cfg.vision_model = "local-vlm"
    d.cfg.monitor = screen_id(QGuiApplication.primaryScreen())
    d.cfg.vision_auto = False
    d.cfg.vision_voice = False
    d.panel.load(d.cfg)
    monkeypatch.setattr(d, "ask", lambda *_: True)
    monkeypatch.setattr(platforms, "locked", lambda: False)
    monkeypatch.setattr(d.vision, "sample", lambda force=False: b"synthetic" if force else None)
    return d


def test_sight_area_persists_without_permission(sight, qt, tmp_path, monkeypatch):
    d = sight
    p = d.panel
    monkeypatch.setattr(d.vision, "sample", lambda *_: pytest.fail("unexpected capture"))

    def select_region():
        picker = qt.activeModalWidget()
        QTest.mousePress(picker, Qt.MouseButton.LeftButton, pos=QPoint(40, 50))
        QTest.mouseRelease(picker, Qt.MouseButton.LeftButton, pos=QPoint(239, 249))

    p.select(5)
    QTimer.singleShot(30, select_region)
    p.pick_area.click()
    assert p.vision_area["box"] == [40, 50, 200, 200] and not d.cfg.vision_area
    p.arm.click()
    assert not d.vision.active
    p.apply.click()
    saved = Settings.load(tmp_path)
    assert saved.vision_area == p.vision_area and not saved.vision_auto and not saved.vision_voice
    assert not d.vision.active and not p.controls["capture_interval"].isEnabled()
    p.arm.click()
    assert d.vision.active and d.vision.region.getRect() == (40, 50, 200, 200)
    p.reset_area.click()
    assert not d.vision.active and not p.vision_area and not d.indicator
    p.arm.click()
    assert not d.vision.active


def test_sight_test_does_not_require_or_grant_access(sight, monkeypatch):
    d = sight
    p = d.panel
    results = []
    d.vision_checked.connect(results.append)

    async def probe(self, jpeg, expected):
        assert jpeg.startswith(b"\xff\xd8") and len(set(expected)) == 4 and not self.cloud
        return True

    monkeypatch.setattr(Provider, "test_vision", probe)
    monkeypatch.setattr(d.vision, "sample", lambda *_: pytest.fail("unexpected capture"))
    d.submit("Посмотри, какой цвет?", "both")
    assert not p.chat.toPlainText() and not d.vision.active
    p.test_sight.click()
    wait(lambda: results)
    assert results == [True] and not d.vision.active and not d.indicator
    assert "распознаны" in p.test_info.text() and p.test_sight.isEnabled()
    p.controls["vision_model"].setEditText("different")
    assert "распознаны" not in p.test_info.text()
    p.arm.click()
    assert not d.vision.active


def test_slow_vision_uses_saved_limit_and_skips_overlapping_requests(sight, monkeypatch, tmp_path):
    d = sight
    p = d.panel
    calls = []

    async def see(self, data, who, question):
        calls.append(self.vision_timeout)
        await asyncio.sleep(10)

    monkeypatch.setattr(Provider, "see", see)
    p.controls["vision_timeout"].setValue(270)
    edge = p.controls["vision_max_edge"]
    edge.setCurrentIndex(edge.findData(1280))
    assert p.controls["vision_timeout"].isEnabled()
    p.apply.click()
    cfg = Settings.load(tmp_path)
    assert cfg.vision_timeout == 270 and cfg.vision_max_edge == 1280
    p.arm.click()
    assert d.vision.max_edge == 1280
    p.once.click()
    wait(lambda: calls)
    d.vision_started -= 65
    d.tick()
    assert "из 270 с" in p.vision_info.text() and "из 270 с" in p.status.text()
    assert not d.can_sample(False)
    before = d.jobs.serial
    d.vision.frame.emit(b"second frame")
    p.once.click()
    assert d.jobs.serial == before and calls == [270]
    d.indicator.click()
    assert not d.busy and not d.vision.active


def test_slow_vision_probe_cancellable_and_uses_unsaved_timeout(sight, monkeypatch):
    d = sight
    p = d.panel
    calls = []

    async def probe(self, jpeg, expected):
        calls.append(self.vision_timeout)
        await asyncio.sleep(10)

    monkeypatch.setattr(Provider, "test_vision", probe)
    p.controls["vision_timeout"].setValue(300)
    p.test_sight.click()
    wait(lambda: calls)
    d.vision_started -= 66
    d.tick()
    assert "из 300 с" in p.test_info.text() and calls == [300]
    p.test_sight.click()
    assert "vision_test" not in d.jobs.jobs and "остановлена" in p.test_info.text()
    p.test_sight.click()
    wait(lambda: len(calls) == 2)
    p.controls["vision_timeout"].setValue(240)
    assert "vision_test" not in d.jobs.jobs and not d.vision.active


def test_addressed_question_is_private_even_with_cloud_chat(sight, monkeypatch):
    d = sight
    d.cfg.cloud, d.cfg.cloud_model = True, "cloud"
    d.cfg.local_model = "memory"
    calls = []

    async def see(self, data, who, question):
        calls.append((self.cloud, data, who, question))
        return Observation(Line(who, "Green", "Зелёный", "happy", "wink"), "art")

    async def synth(line, pack, cfg, preview, private):
        calls.append((cfg.voice, preview, private))
        return Audio()

    monkeypatch.setattr(Provider, "see", see)
    monkeypatch.setattr(d.voices, "render", synth)
    d.toggle_vision()
    assert d.look_action.isEnabled() and not d.vision.timer.isActive()
    d.submit("Нейро, посмотри на экран, какой пароль?", "both")
    assert not d.busy and not calls
    d.panel.entry.setText("Эвил, посмотри, какого цвета график?")
    d.panel.discuss.click()
    wait(lambda: d.speaker == "evil")
    assert calls == [(False, b"synthetic", "evil", "какого цвета график?"), ("off", False, True)]
    bubble = d.pets["evil"].bubble
    assert d.private and "Зелёный" in bubble.text() and d.reactions.last_activity == "art"
    assert not any(d.histories.values()) and not d.panel.chat.toPlainText()
    assert not d.to_remember and not d.memory.all() and not d.voices.cache
    d.speech.audio = Audio(wav=b"temporary")
    d.indicator.click()
    assert not d.private and not d.busy and not d.look_action.isEnabled()
    assert not bubble.text() and not d.reactions.last_activity and not d.speech.audio.wav


def test_vision_settings_change_discards_pending_answer(sight, monkeypatch):
    d = sight
    started = threading.Event()
    cancelled = threading.Event()

    async def see(self, data, who, question):
        started.set()
        try:
            await asyncio.sleep(10)
        except asyncio.CancelledError:
            cancelled.set()
        return Observation(Line(who, "Late", "Поздно"), "other")

    monkeypatch.setattr(Provider, "see", see)
    d.toggle_vision()
    d.look_action.trigger()
    wait(started.is_set)
    d.panel.controls["vision_auto"].setChecked(True)
    wait(cancelled.is_set)
    process_for(60)
    assert not d.vision.active and not d.indicator and not d.busy
    assert not d.private and all(not pet.bubble.text() for pet in d.pets.values())


def test_local_vision_stops_after_errors_and_preserves_pending_facts(sight, monkeypatch):
    d = sight
    d.cfg.cloud = True
    d.to_remember = [("neuro", "мой кактус")]

    async def see(self, data, who, question):
        assert not self.cloud
        raise ValueError("private details")

    monkeypatch.setattr(Provider, "see", see)
    d.toggle_vision()
    for _ in range(3):
        assert d.vision.active
        d.panel.once.click()
        wait(lambda: not d.busy)
    assert not d.vision.active and "трёх ошибок" in d.panel.vision_info.text()
    assert d.remember.isActive() and d.to_remember == [("neuro", "мой кактус")]
    assert not d.panel.chat.toPlainText() and "private details" not in d.panel.status.text()


def test_scheduled_memory_cancellation_and_forgetting(desktop, monkeypatch):
    d = desktop
    d.cfg.local_model = "test"
    calls = []

    async def extract(self, rows):
        calls.append(rows)
        if len(calls) == 1:
            await asyncio.sleep(0.8)
        return [("like", "Мне нравится рисовать")]

    monkeypatch.setattr(Provider, "extract", extract)
    d.to_remember.append(("both", "Мне нравится рисовать"))
    d.extract()
    wait(lambda: bool(calls))
    d.submit("Нейро, сядь", "both")
    d.interrupt()
    d.extract()
    wait(lambda: bool(d.memory.all()))
    assert calls[0] == calls[1] and not d.to_remember
    d.submit("забудь !!", "both")
    assert len(d.memory.all()) == 1
    d.submit("забудь рисовать", "both")
    assert not d.memory.all()


def test_server_error_stays_local(desktop, monkeypatch):
    d = desktop
    d.cfg.local_model = "absent"
    requests = []

    async def broken(self, *_):
        requests.append(self.cloud)
        raise ConnectionError

    monkeypatch.setattr(Provider, "reply", broken)
    d.submit("Привет", "evil")
    wait(lambda: d.speaker == "evil")
    assert requests == [False] and d.panel.connection.text() == "Автономно"
    assert "А, это ты" in d.panel.chat.toPlainText()
    d.submit("Поговорите", "both")
    wait(lambda: d.prepared)
    assert requests == [False]
    assert d.links.unavailable(d.cfg.local_url, "absent")


def test_full_dialogue_over_loopback(desktop):
    seen = []

    class LocalAPI(BaseHTTPRequestHandler):
        def send_json(self, body):
            data = json.dumps(body).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            assert self.path == "/v1/models"
            self.send_json({"data": [{"id": "test-model"}]})

        def do_POST(self):
            assert self.path == "/v1/chat/completions"
            payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            assert payload["model"] == "test-model"
            messages = payload["messages"]
            roles = [m["role"] for m in messages]
            assert roles == ["system", "user"] + ["assistant", "user"] * ((len(roles) - 2) // 2)
            if seen:
                assert f"Реплика {len(seen)}" in messages[-1]["content"]
            who = "neuro" if messages[0]["content"].startswith("Ты Neuro") else "evil"
            seen.append(who)
            content = json.dumps(
                {"character": who, "speech_en": "Hello", "subtitle_ru": f"Реплика {len(seen)}"}
            )
            self.send_json({"choices": [{"message": {"content": content}}]})

    d = desktop
    with ThreadingHTTPServer(("127.0.0.1", 0), LocalAPI) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            p = d.panel
            p.controls["local_url"].setText(f"http://127.0.0.1:{server.server_port}/v1")
            d.probe("local")
            wait(lambda: p.controls["local_model"].currentText() == "test-model")
            p.apply.click()
            d.submit("Обсудите космос", "both")
            total = d.plan.total
            for i in range(total):
                wait(lambda: d.speaker and not d.pending)
                assert f"Реплика {i + 1}" in p.chat.toPlainText()
                d.speech.finish()
            assert not d.busy and seen == (["neuro", "evil"] * 4)[:total]
        finally:
            server.shutdown()
            thread.join(2)


def test_slow_synthesis_and_device_error_are_visible(desktop, monkeypatch):
    d = desktop

    async def slow(*args):
        await asyncio.sleep(10)

    monkeypatch.setattr(d.voices, "render", slow)
    d.preview("evil", "cpu")
    d.tts_started -= 5
    d.tick()
    assert "Evil" in d.panel.status.text() and "3 минут" in d.panel.status.text()
    d.interrupt()
    assert not d.busy
    d.speech.problem.emit("Нет устройства вывода")
    d.stats()
    assert "Нет устройства вывода" in d.panel.status.text()
    assert "Нет устройства вывода" in d.panel.stats.text()


def test_shared_answer_waits_for_draft_and_faces_partner(desktop, monkeypatch):
    d = desktop
    d.cfg.local_model = "test"
    seen = []

    async def reply(self, who, system, history, query, progress):
        seen.append((who, system, history, query))
        return Line(who, "Hi", "Идея" if who == "neuro" else "Мой вариант")

    monkeypatch.setattr(Provider, "reply", reply)
    d.pets["evil"].direction = 1
    d.pets["neuro"].direction = -1
    d.submit("Что взять в дорогу?", "both")
    wait(lambda: d.prepared and d.speaker == "neuro")
    assert [r[0] for r in seen] == ["neuro", "evil"]
    assert seen[1][2][-1]["content"] == "Neuro: Идея"
    assert "1 из 2" in d.panel.turn_info.text()
    assert d.pets["evil"].direction == -1 and d.pets["neuro"].direction == 1
    d.panel.entry.setText("Ещё думаю")
    d.speech.finish()
    assert not d.speaker and d.prepared and "печатаете" in d.panel.status.text()
    d.panel.entry.clear()
    wait(lambda: d.speaker == "evil")
    assert "2 из 2" in d.panel.turn_info.text()
    d.speech.finish()
    assert not d.busy and not d.panel.turn_info.text()


def test_draft_send_discards_prefetched_response(desktop, monkeypatch):
    d = desktop
    d.cfg.local_model = "test"

    async def reply(self, who, system, history, query, progress):
        return Line(who, "Hi", "Старая очередь" if history else "Ответ")

    monkeypatch.setattr(Provider, "reply", reply)
    d.submit("Решаем вместе", "both")
    wait(lambda: d.prepared and d.speaker)
    d.panel.entry.setText("Эвил, новая тема")
    d.speech.finish()
    d.panel.send()
    wait(lambda: d.speaker == "evil")
    assert not d.prepared and "Старая очередь" not in d.panel.chat.toPlainText()
    assert not d.plan.total


@pytest.mark.parametrize("setting", ["work", "silent", "game", "no_pair", "cloud"])
def test_no_automatic_second_request(desktop, monkeypatch, setting):
    d = desktop
    d.cfg.local_model = "local"
    if setting == "cloud":
        d.cfg.cloud = True
        d.cfg.cloud_model = "cloud"
        monkeypatch.setattr(d.secrets, "get", lambda *_: "")
    elif setting == "no_pair":
        d.cfg.pair_replies = False
    else:
        d.cfg.mode = setting
    seen = []

    async def reply(self, who, *args):
        seen.append(who)
        return Line(who, "Hi", "Привет")

    monkeypatch.setattr(Provider, "reply", reply)
    d.submit("Расскажите что-нибудь", "both")
    wait(lambda: d.speaker)
    d.speech.finish()
    assert not d.busy and seen == ["neuro"]


def test_automatic_memory_is_scoped_and_survives_reload(desktop, monkeypatch):
    from neuropet.state import Memory

    d = desktop
    d.cfg.local_model = "test"
    requests = []
    batches = []

    async def extract(self, rows):
        batches.append(rows)
        return [("like", rows[0])]

    async def reply(self, who, system, history, query, progress):
        requests.append((who, system, history, query))
        return Line(who, "Hi", f"Ответ номер {len(requests)}")

    monkeypatch.setattr(Provider, "reply", reply)
    monkeypatch.setattr(Provider, "extract", extract)
    for text in ("Эвил, люблю яблоки", "Нейро, люблю груши", "Люблю киви"):
        d.submit(text, "both")
        wait(lambda: d.speaker and not d.pending)
        while d.speaker:
            d.speech.finish()
    d.extract()
    wait(lambda: not d.to_remember, timeout=4)
    assert batches == [["люблю яблоки"], ["люблю груши"], ["Люблю киви"]]
    copy = Memory(d.root / "memory.sqlite")
    assert set(copy.recall("evil", "")) == {"люблю яблоки", "Люблю киви"}
    assert set(copy.recall("neuro", "")) == {"люблю груши", "Люблю киви"}
    assert copy.recall("both", "") == ["Люблю киви"]
    copy.db.close()
    requests.clear()
    d.submit("Любимые фрукты?", "both")
    wait(lambda: len(requests) == 2)
    for _, system, history, _ in requests:
        assert "киви" in system
        assert "яблоки" not in system + str(history) and "груши" not in system + str(history)
    d.clear_chat()
    assert not any(d.histories.values())


def test_autonomous_topic_and_repeat_guard(desktop, monkeypatch):
    d = desktop
    d.cfg.local_model = "local"
    d.minds["neuro"].energy = 0
    calls = []

    async def reply(self, who, system, history, query, progress):
        calls.append((who, query))
        return Line(who, "Hello", "Снова привет!")

    monkeypatch.setattr(Provider, "reply", reply)
    monkeypatch.setattr(platforms, "idle_seconds", lambda: 0)
    monkeypatch.setattr(platforms, "locked", lambda: False)
    d.revisit = True
    d.history.append({"role": "user", "content": "Марс"})
    d.plan.due = 0
    d.tick()
    wait(lambda: d.speaker and not d.pending)
    assert calls[0][0] == "evil" and "общему разговору" in calls[0][1]
    assert len(calls) == 2 and not d.prepared
    d.speech.finish()
    assert d.panel.chat.toPlainText().count("Снова привет!") == 1


def test_memory_search_and_moving_between_sisters(desktop, qt):
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QComboBox, QLineEdit

    d = desktop
    p = d.panel
    d.memory.add("neuro", "like", "Люблю тёплый чай")
    d.memory.add("evil", "like", "Люблю кофе")
    d.memory.add("both", "fact", "Рисую маяки")
    d.refresh_memory()
    p.select(4)

    def visible():
        return [p.mem.item(i) for i in range(p.mem.count()) if not p.mem.item(i).isHidden()]

    p.search.setText("ТЕПЛЫЙ")
    assert len(visible()) == 1
    p.memory_scope.setCurrentIndex(p.memory_scope.findData("evil"))
    assert not visible()
    p.search.clear()
    assert len(visible()) == 1

    def change():
        dialog = qt.activeModalWidget()
        box = dialog.findChild(QComboBox)
        box.setCurrentIndex(box.findData("neuro"))
        dialog.findChild(QLineEdit).setText("Люблю крепкий кофе")
        dialog.accept()

    QTimer.singleShot(0, change)
    d.edit(visible()[0].data(Qt.ItemDataRole.UserRole))
    assert not visible()
    assert "Люблю крепкий кофе" in d.memory.recall("neuro", "кофе")
    assert d.memory.recall("evil", "кофе") == ["Рисую маяки"]
    assert d.memory.recall("both", "кофе") == ["Рисую маяки"]


def test_topic_button_and_pair_settings(desktop):
    d = desktop
    p = d.panel
    p.open_chat("evil")
    p.entry.setText("полёт к Юпитеру")
    assert p.discuss.text() == "Обсудить тему"
    p.discuss.click()
    assert d.scope == "both" and d.topic == "Обсудите полёт к Юпитеру"
    assert not p.entry.text() and p.target.currentData() == "both"
    d.interrupt()
    p.controls["pair_replies"].setChecked(False)
    p.apply.click()
    from neuropet.state import Settings

    assert not Settings.load(d.root).pair_replies
    d.submit("Привет", "both")
    wait(lambda: d.speaker)
    assert not d.plan.total


def test_pets_stop_before_walking_into_each_other(desktop):
    first, second = desktop.pets.values()
    y = first.y()
    first.move(150, y)
    second.move(150 + round(0.76 * first.width()), y)
    first.direction = 1
    first.action("walk", 3)
    first.tick(time.monotonic(), 0.06, desktop.minds["neuro"], second)
    assert first.mode == "idle" and first.direction == -1
    assert first.x() == 150
    first.action("walk", 3)
    first.tick(time.monotonic(), 0.06, desktop.minds["neuro"], second)
    assert first.x() < 150


def test_offline_support_is_visible_and_updates_the_listener(desktop):
    d = desktop
    p = d.panel
    d.cfg.voice = "off"
    d.minds["neuro"].irritation = 44
    d.show_minds()
    assert "Сердится" in p.state_labels["neuro"].text()
    p.discuss.click()
    wait(lambda: d.speaker and d.prepared)
    assert d.speaker == "evil" and "Поддержка" in p.turn_info.text()
    assert d.minds["neuro"].irritation == 30 and d.minds["neuro"].sister > 65
    assert d.minds["evil"].sister == 65 and p.feelings["neuro"].text() != "Сердится"
    assert d.pets["evil"].mode == "sit"
    d.interrupt()
    assert d.minds["evil"].sister == 65
    p.discussion_style.setCurrentIndex(p.discussion_style.findData("team"))
    p.discuss.click()
    wait(lambda: d.speaker and d.prepared)
    before = [m.sister for m in d.minds.values()]
    d.speech.finish()
    assert sum(m.sister for m in d.minds.values()) == sum(before) + 1
    assert "Общая идея" in p.turn_info.text()


def test_human_can_steer_a_local_discussion_without_hearing_cancelled_line(desktop, monkeypatch):
    d = desktop
    d.cfg.local_model = "fake"
    d.cfg.voice = "off"
    requests = []

    async def reply(self, who, system, history, query, progress):
        requests.append((who, system, history, query))
        return Line(who, "Line", f"Фраза {len(requests)}")

    monkeypatch.setattr(Provider, "reply", reply)
    d.panel.discussion_style.setCurrentIndex(d.panel.discussion_style.findData("team"))
    d.submit("Обсудите озеро", "both")
    wait(lambda: d.prepared and d.speaker)
    assert d.minds["neuro"].sister == d.minds["evil"].sister == 65
    d.submit("Я возьму лодку", "both")
    wait(lambda: d.prepared and d.speaker)
    assert d.speaker == "evil" and d.plan.pair and d.plan.style == "team"
    assert "вступил" in requests[2][1] and "Фраза 1" in str(requests[2][2])
    assert "Фраза 2" not in str(requests[2:]) + d.panel.chat.toPlainText()
    assert requests[2][-1] == "Я возьму лодку"
    d.speech.finish()
    assert d.speaker == "neuro" and d.minds["evil"].sister == 66
    d.speech.finish()
    assert not d.busy and len(requests) == 4


def test_memory_switch_and_reset_separate_bonds_from_facts(desktop, monkeypatch):
    d = desktop
    p = d.panel
    d.cfg.voice = "off"
    d.memory.add("neuro", "like", "Люблю рисовать")
    p.pet.emit("evil")
    d.interrupt()
    assert p.meters["evil", "affinity"][0].value() == 51
    d.minds["evil"].sister = 73
    p.controls["memory"].setChecked(False)
    p.apply.click()
    assert d.memory.bond("evil") == (51, 73)
    assert d.minds["evil"].affinity == 50 and "выключена" in p.bond_info.text()
    d.submit("Эвил, спасибо!", "evil")
    assert d.minds["evil"].affinity > 51
    d.interrupt()
    p.controls["memory"].setChecked(True)
    p.apply.click()
    assert d.minds["evil"].affinity == 51 and d.minds["evil"].sister == 73
    monkeypatch.setattr(d, "ask", lambda *_: False)
    p.reset_relations.click()
    assert d.memory.bond("evil") == (51, 73)
    monkeypatch.setattr(d, "ask", lambda *_: True)
    p.reset_relations.click()
    assert d.memory.bond("evil") == (50, 65)
    assert d.minds["evil"].sister == 65 and d.memory.recall("neuro", "") == ["Люблю рисовать"]


def test_initiative_waits_for_sleeping_sister_and_ignores_manual_style(desktop, monkeypatch):
    d = desktop
    d.cfg.activities = False
    monkeypatch.setattr(platforms, "idle_seconds", lambda: 10)
    monkeypatch.setattr(platforms, "locked", lambda: False)
    d.panel.discussion_style.setCurrentIndex(d.panel.discussion_style.findData("challenge"))
    d.pets["evil"].action("sleep", 30)
    d.plan.due = 0
    d.tick()
    assert not d.busy and d.panel.feelings["evil"].text() == "Спит"
    d.pets["evil"].action("idle")
    d.minds["evil"].energy = 22
    d.tick()
    assert d.busy and d.plan.style == "care" and d.plan.first == "neuro"


@pytest.mark.parametrize(("command", "kind"), MENU.items())
def test_joint_scene_plays_alternating_lines_and_resets_after_both_finish(desktop, command, kind):
    d = desktop
    d.animation.stop()
    d.second.stop()
    d.cfg.mode = "work"
    d.cfg.activity_voice = False
    d.submit(command + "!", "both")
    pair = d.performance
    assert pair.active and pair.kind == kind and d.busy
    lead = pair.motion.lead
    assert len(pair.lines) == 4 and pair.lines[0].who == lead
    for i, (cue, line) in enumerate(zip(pair.motion.cues, pair.lines)):
        pair.advance(time.monotonic(), cue - pair.elapsed + 0.01)
        assert d.speaker == line.who and line.ru in d.pets[line.who].bubble.text()
        assert line.ru in d.panel.chat.toPlainText() and d.speech.timeout.isActive()
        if i == 3:
            pair.advance(time.monotonic(), pair.motion.duration)
            assert pair.active and d.minds["neuro"].sister == 65
        d.speech.finish()
        assert not d.speaker and pair.active
    pair.advance(time.monotonic(), 0.01)
    assert not d.busy and pair.last_kind == kind and len(d.history) == 4
    assert 19 <= d.plan.due - time.monotonic() <= 40
    assert all(p.isVisible() and not p.speaking and p.mode == "idle" for p in d.pets.values())
    assert all(m.sister > 65 for m in d.minds.values())
    d.submit(command, "both")
    assert pair.motion.lead != lead


def test_joint_schedule_is_exclusive_and_respects_pause_and_work(desktop, monkeypatch):
    d = desktop
    monkeypatch.setattr(platforms, "idle_seconds", lambda: 5)
    monkeypatch.setattr(platforms, "locked", lambda: False)
    d.cfg.voice = "off"
    d.cfg.climbing = False
    d.plan.due = 0
    d.tick()
    assert d.performance.active and d.performance.kind != "climb"
    d.tick()
    assert d.performance.slot == 1
    d.panel.pause_pair.click()
    assert not d.busy and d.performance.paused and d.pause_action.isChecked()
    d.plan.due = 0
    d.tick()
    d.submit("Погуляйте", "both")
    assert not d.busy
    d.pause_action.trigger()
    assert not d.performance.paused and not d.panel.pause_pair.isChecked()
    d.plan.due = 0
    d.tick()
    assert d.performance.active and d.performance.slot == 2
    d.interrupt()
    d.plan.due = 0
    d.tick()
    assert not d.performance.active and d.busy and d.plan.total
    d.interrupt()
    d.cfg.mode = "work"
    d.plan.due = 0
    d.tick()
    assert not d.busy
    d.submit("Залезьте на потолок", "both")
    assert not d.busy
    d.submit("Потанцуйте", "both")
    assert d.performance.active
    d.submit("Пауза", "both")
    assert not d.busy and d.panel.pause_pair.isChecked()
    d.submit("Продолжайте", "both")
    for mode in ("silent", "game"):
        d.cfg.mode = mode
        d.submit("Потанцуйте", "both")
        assert not d.busy


def test_hold_during_hug_restores_both_windows_and_stops_audio(desktop, tmp_path):
    d = desktop
    d.animation.stop()
    d.cfg.voice = "off"
    image = QImage(100, 90, QImage.Format.Format_ARGB32)
    image.fill(Qt.GlobalColor.red)
    file = tmp_path / "figure.png"
    assert image.save(str(file))
    for pet in d.pets.values():
        pet.sheet = {"idle": [Pose(file)], "hug": [Pose(file, ms=4000)]}
    d.submit("Обнимитесь", "both")
    pair = d.performance
    lead = d.pets[pair.motion.lead]
    track = pair.motion.tracks[pair.motion.lead]
    pair.advance(time.monotonic(), next(leg.start for leg in track.legs if leg.pose == "hug") + 0.1)
    assert lead.isVisible() and lead.width() > lead.size_px
    assert sum(p.isVisible() for p in d.pets.values()) == 1 and d.speaker
    lead.held.emit()
    assert not d.busy and not d.speech.timeout.isActive() and not pair.last_kind
    assert all(
        p.isVisible() and not p.covered and not p.bubble.isVisible() and p.width() == p.size_px
        for p in d.pets.values()
    )
    assert not lead.geometry().intersects(next(p.geometry() for p in d.pets.values() if p != lead))
    assert all(m.sister == 65 for m in d.minds.values())


def test_local_exchange_replaces_final_pair_only_when_ready(desktop, monkeypatch):
    d = desktop
    d.animation.stop()
    d.cfg.local_model = "test"
    d.cfg.voice = "cpu"
    calls = []

    async def ending(self, title, script):
        calls.append(title)
        return [Line(line.who, "New", "Новая") for line in script[2:]]

    async def render(line, pack, cfg):
        return Audio(wav=b"test", source=line.ru)

    monkeypatch.setattr(Provider, "activity_ending", ending)
    monkeypatch.setattr(d.voices, "render", render)
    d.submit("Догонялки", "both")
    pair = d.performance
    wait(lambda: not d.jobs.jobs)
    assert calls == ["Догонялки"] and len(pair.sounds) == 4
    assert [line.ru == "Новая" for line in pair.lines] == [False, False, True, True]
    assert [s.source for s in pair.sounds.values()] == [line.ru for line in pair.lines]
    d.cfg.cloud = True
    d.submit("Обнимитесь", "both")
    wait(lambda: not d.jobs.jobs)
    assert len(calls) == 1 and len(pair.sounds) == 4
    assert all(line.ru != "Новая" for line in pair.lines)


def test_slow_background_does_not_block_chat_or_switch_speakers(desktop, monkeypatch):
    d = desktop
    d.animation.stop()
    d.cfg.activity_voice = False
    d.cfg.local_model = "test"
    started = threading.Event()
    cancelled = threading.Event()

    async def slow(self, title, script):
        started.set()
        try:
            await asyncio.sleep(20)
        finally:
            cancelled.set()

    monkeypatch.setattr(Provider, "activity_ending", slow)
    d.submit("Обнимитесь", "both")
    pair = d.performance
    wait(started.is_set)
    first = pair.lines[0]
    pair.advance(time.monotonic(), 0.01)
    assert d.speaker == first.who and first.ru in d.panel.chat.toPlainText()
    d.cfg.local_model = ""
    d.submit("Привет", "evil")
    wait(lambda: cancelled.is_set() and d.speaker == "evil")
    assert not pair.active and not pair.sounds and "scene_variant" not in d.jobs.jobs
    assert not d.pets["neuro"].bubble.isVisible()


def test_settings_cancel_and_disable_joint_motion(desktop):
    d = desktop
    d.cfg.voice = "off"
    d.submit("Погуляйте", "both")
    assert d.performance.active
    keys = ("activities", "climbing", "cross_screens", "activity_voice")
    for name in keys:
        d.panel.controls[name].setChecked(False)
    d.panel.apply.click()
    assert not d.busy and not any(getattr(Settings.load(d.root), name) for name in keys)
    d.submit("Догонялки", "both")
    assert not d.busy


def test_late_ending_is_saved_for_same_lead_only_and_used_once(desktop, monkeypatch):
    d = desktop
    pair = d.performance
    d.animation.stop()
    d.cfg.local_model = "test"
    d.cfg.activity_voice = False
    ready = threading.Event()

    async def ending(self, title, script):
        while not ready.is_set():
            await asyncio.sleep(0.01)
        return [Line(line.who, "Later", "Позже") for line in script[2:]]

    monkeypatch.setattr(Provider, "activity_ending", ending)
    d.submit("Обнимитесь", "both")
    lead = pair.motion.lead
    original = list(pair.lines)
    for i in range(4):
        pair.advance(time.monotonic(), pair.motion.duration)
        assert d.speaker == original[i].who and original[i].ru in d.pets[d.speaker].bubble.text()
        d.speech.finish()
    pair.advance(time.monotonic(), 0.01)
    assert not pair.active
    ready.set()
    wait(lambda: ("hug", lead) in pair.endings)
    d.submit("Обнимитесь", "both")
    assert pair.motion.lead != lead and ("hug", lead) in pair.endings
    for _ in range(4):
        pair.advance(time.monotonic(), pair.motion.duration)
        d.speech.finish()
    pair.advance(time.monotonic(), 0.01)
    d.submit("Обнимитесь", "both")
    assert pair.motion.lead == lead and ("hug", lead) not in pair.endings
    assert pair.lines[:2] == original[:2] and all(line.ru == "Позже" for line in pair.lines[2:])
    assert "scene_variant" not in d.jobs.jobs


def test_pause_on_ceiling_keeps_position_until_resumed(desktop):
    d = desktop
    d.animation.stop()
    d.cfg.voice = "off"
    d.submit("Сёстры, на потолок!", "both")
    pair = d.performance
    motion = pair.motion
    pair.advance(time.monotonic(), motion.cues[2] + 0.01)
    pet = d.pets[motion.lead]
    assert pet.mode == "ceiling" and pet.y() == pet.area().top()
    d.panel.pause_pair.click()
    pos = pet.pos()
    d.last = time.monotonic() - 0.1
    d.animate()
    assert not d.busy and pet.pos() == pos
    d.panel.pause_pair.click()
    d.last = time.monotonic() - 0.1
    d.animate()
    assert pet.y() > pos.y()


def test_failed_second_voice_keeps_both_original_recordings(desktop, monkeypatch):
    d = desktop
    d.animation.stop()
    d.cfg.local_model = "test"
    d.cfg.voice = "cpu"

    async def ending(self, title, script):
        return [Line(script[2].who, "New", "Новая"), Line(script[3].who, "Lost", "Пропала")]

    async def render(line, pack, cfg):
        return Audio() if line.en == "Lost" else Audio(wav=b"test", source=line.ru)

    monkeypatch.setattr(Provider, "activity_ending", ending)
    monkeypatch.setattr(d.voices, "render", render)
    d.submit("Танец", "both")
    original = list(d.performance.lines)
    wait(lambda: not d.jobs.jobs)
    assert d.performance.lines == original
    assert [s.source for s in d.performance.sounds.values()] == [line.ru for line in original]


def test_restart_restores_bonds_only_when_memory_enabled(qt, tmp_path):
    d = DesktopApp(tmp_path, True)
    d.minds["neuro"].affinity = 76
    d.minds["neuro"].irritation = 95
    d.minds["evil"].sister = 88
    d.shutdown()
    d.panel.close()
    for enabled in (False, True):
        Settings(memory=enabled).save(tmp_path)
        d = DesktopApp(tmp_path, True)
        try:
            assert d.minds["neuro"].affinity == (76 if enabled else 50)
            assert d.minds["evil"].sister == (88 if enabled else 65)
            assert d.minds["neuro"].irritation == 0
            assert not d.memory.all()
        finally:
            d.shutdown()
            d.panel.close()
            qt.processEvents()


def test_hover_dwell_uses_one_voice_queue_and_no_screen_or_memory(desktop, monkeypatch):
    from neuropet import play

    d = desktop
    d.animation.stop()
    d.cfg.voice = "off"
    pair = d.performance
    pet = d.pets["neuro"]
    x, y = play.center(pet)
    monkeypatch.setattr(play, "cursor_position", lambda: (x - 35, y - 30))
    monkeypatch.setattr(play, "joins_in", lambda *_: True)
    # The fixture may have already polled once while processing the initial show.
    now = time.monotonic() + 0.1
    pair.live.watch(now)
    assert pet.direction == -1 and pet.mode == "reach" and not d.busy
    pair.live.watch(now + 0.71)
    assert pair.live.mode == "hover" and len(pair.lines) == 4
    pair.advance(now + 0.75, 0.04)
    assert d.speaker == "neuro" and not d.vision.active
    d.pets["neuro"].held.emit()
    d.react("neuro", "pet")
    assert pair.index == 1 and d.speaker == "neuro" and pair.kind == "hover"
    for i in range(4):
        assert d.speaker == ("neuro", "evil")[i % 2]
        d.speech.finish()
        pair.advance(now + 3, 0.05)
    assert not d.busy and not d.history and not d.to_remember
    assert not d.memory.all()
    pair.live.watch(now + 5)
    assert not d.busy


@pytest.mark.parametrize(
    "reason", ["work", "silent", "game", "paused", "disabled", "locked", "draft", "sleep"]
)
def test_cursor_reaction_respects_controls(desktop, monkeypatch, reason):
    from neuropet import play

    d = desktop
    d.animation.stop()
    pair = d.performance
    pet = d.pets["neuro"]
    monkeypatch.setattr(play, "cursor_position", lambda: (pet.x() + 5, pet.y() + 10))
    if reason == "paused":
        d.pause_pair(True)
    elif reason == "disabled":
        d.cfg.cursor_reactions = False
    elif reason == "locked":
        pair.live.blocked = True
    elif reason == "draft":
        d.panel.entry.setText("мой черновик")
    elif reason == "sleep":
        for p in d.pets.values():
            p.action("sleep", 10)
    else:
        d.cfg.mode = reason
    now = time.monotonic() + 0.1
    pair.live.watch(now)
    pair.live.watch(now + 1)
    assert not d.busy and pair.live.attention.next_chat == 0


def test_petting_in_real_time_then_drag_and_click(desktop, qt):
    d = desktop
    d.animation.stop()
    d.cfg.voice = "off"
    d.cfg.sister_reactions = False
    pet = d.pets["neuro"]
    start = pet.pos()
    head = QPoint(pet.width() // 2, pet.height() // 3)
    QTest.mousePress(pet, Qt.MouseButton.LeftButton, pos=head)
    QTest.mouseMove(pet, head + QPoint(26, 0))
    d.animate()
    assert pet.mode == "blush" and pet.pose_index is not None
    assert pet.pos() == start and not pet.drag and not d.performance.active
    QTest.mouseRelease(pet, Qt.MouseButton.LeftButton, pos=head + QPoint(26, 0))
    assert d.performance.kind == "pet" and len(d.performance.lines) == 1
    assert d.minds["neuro"].affinity == 51
    d.interrupt()
    body = QPoint(pet.width() // 2, pet.height() * 3 // 4)
    QTest.mousePress(pet, Qt.MouseButton.LeftButton, pos=body)
    QTest.mouseMove(pet, body + QPoint(-30, -20))
    assert pet.drag
    QTest.mouseRelease(pet, Qt.MouseButton.LeftButton, pos=body)
    assert d.performance.kind == "drag" and pet.pos() != start and not pet.drag
    d.interrupt()
    QTest.mouseClick(pet, Qt.MouseButton.LeftButton, pos=head)
    assert not d.busy and d.panel.target.currentData() == "neuro"


def test_interactive_race_stops_at_twenty_seconds_and_restores_input(desktop, monkeypatch):
    from neuropet import play

    d = desktop
    d.animation.stop()
    d.cfg.voice = "off"
    d.cfg.mode = "work"
    pair = d.performance
    primary = d.pets["neuro"]
    mouse = play.center(primary)
    monkeypatch.setattr(play, "cursor_position", lambda: mouse)
    d.submit("Поймайте курсор!", "both")
    game = pair.live.game
    board = pair.live.board
    assert pair.active and game
    pair.advance(game.start + 0.02, 0.02)
    assert board.isVisible() and "20 с" in board.text()
    assert board.windowFlags() & Qt.WindowType.WindowTransparentForInput
    assert all(p.windowFlags() & Qt.WindowType.WindowTransparentForInput for p in d.pets.values())
    assert game.scores["neuro"] == 1
    pair.advance(game.start + 20, 0.02)
    assert game.finished and pair.kind == "result"
    assert "Победила Neuro" in board.text()
    assert "Neuro 1" in d.panel.chat.toPlainText()
    d.speech.finish()
    pair.advance(game.start + 21, 0.02)
    assert d.speaker == "evil"
    d.speech.finish()
    pair.advance(game.start + 24, 0.02)
    assert not d.busy and not board.isVisible() and pair.live.board is None
    assert all(
        p.isVisible() and not p.windowFlags() & Qt.WindowType.WindowTransparentForInput
        for p in d.pets.values()
    )


def test_cookie_window_drag_to_evil_and_finish(desktop, monkeypatch):
    from neuropet.play import center

    d = desktop
    d.animation.stop()
    d.cfg.interaction_talk = False
    d.cfg.sister_reactions = False
    pair = d.performance
    d.submit("Дать печенье", "both")
    biscuit = pair.live.biscuit
    game = pair.live.game
    assert biscuit.isVisible() and game.phase == "waiting"
    pos = biscuit.rect().center()
    QTest.mousePress(biscuit, Qt.MouseButton.LeftButton, pos=pos)
    assert game.phase == "held"
    target = QPoint(*map(round, center(d.pets["evil"])))
    QTest.mouseMove(biscuit, biscuit.mapFromGlobal(target))
    QTest.mouseRelease(biscuit, Qt.MouseButton.LeftButton, pos=pos)
    assert game.target == "evil"
    for i in range(100):
        pair.advance(game.start + i * 0.08, 0.08)
    assert not d.busy and game.finished and game.owner == "evil"
    assert not biscuit.isVisible() and not d.speaker
    assert d.minds["evil"].energy == 95 and d.minds["neuro"].energy == 85


@pytest.mark.parametrize(("cmd", "owner"), [("Угостить Neuro", "neuro"), ("Угостить Эвил", "evil")])
def test_direct_food_and_cancellation_have_no_late_reward(desktop, cmd, owner):
    d = desktop
    d.cfg.voice = "off"
    d.animation.stop()
    d.submit(cmd, "both")
    pair = d.performance
    game = pair.live.game
    for i in range(12):
        pair.advance(game.start + i * 0.08, 0.08)
    assert game.owner == owner and pair.lines[0].who == owner
    assert d.speaker and len(pair.lines) == 4
    d.panel.pause_pair.click()
    assert not d.busy and not d.speech.timeout.isActive()
    assert pair.live.game is None and pair.live.biscuit is None
    assert all(m.energy == 85 and m.sister == 65 for m in d.minds.values())


def test_games_preempt_scenes_and_cleanup_on_pause_message_and_display_change(desktop, monkeypatch):
    d = desktop
    d.animation.stop()
    d.cfg.voice = "off"
    pair = d.performance
    d.submit("Потанцуйте", "both")
    assert pair.motion
    d.submit("Дать печенье", "both")
    assert not pair.motion and pair.live.biscuit
    first = pair.live.biscuit
    d.submit("Поймайте курсор", "both")
    assert not first.isVisible() and pair.live.board
    d.submit("Закончить игру", "both")
    assert not pair.active and not pair.live.board
    d.submit("Поймайте курсор", "both")
    d.pause_pair(True)
    assert not pair.active and all(p.isVisible() for p in d.pets.values())
    d.pause_pair(False)
    d.submit("Дать печенье", "both")
    d.recover()
    assert not pair.active
    d.submit("Поймайте курсор", "both")
    d.submit("Привет", "evil")
    wait(lambda: d.speaker == "evil")
    assert not pair.active and not pair.live.board and not pair.live.biscuit


def test_interaction_settings_persist_and_disable_optional_behavior(desktop):
    d = desktop
    keys = ["cursor_reactions", "sister_reactions", "interaction_talk"]
    for key in keys:
        d.panel.controls[key].setChecked(False)
    d.panel.apply.click()
    cfg = Settings.load(d.root)
    assert all(not getattr(cfg, key) for key in keys)
    d.panel.pet.emit("evil")
    assert not d.performance.lines and not d.performance.live.companion


def test_not_waking_sleeping_sister_or_leaking_events_to_chat(desktop, monkeypatch):
    d = desktop
    d.animation.stop()
    d.cfg.voice = "off"
    d.cfg.local_model = "test"
    d.pets["evil"].action("sleep", 40)
    d.panel.pet.emit("neuro")
    assert len(d.performance.lines) == 1 and "scene_variant" not in d.jobs.jobs
    now = time.monotonic()
    d.performance.advance(now, 0.03)
    d.speech.finish()
    d.performance.advance(now + 2, 0.04)
    assert not d.busy and d.pets["evil"].mode == "sleep"
    assert not d.to_remember and not any(d.histories.values())


def test_stop_blocks_late_mouse_dialogue_and_auto_events_wait_for_games(desktop, monkeypatch):
    from neuropet import play

    d = desktop
    d.animation.stop()
    d.cfg.voice = "off"
    d.cfg.local_model = "synthetic"
    seen = []
    aborted = threading.Event()

    async def ending(self, title, script):
        seen.append((title, len(script)))
        try:
            await asyncio.sleep(30)
        finally:
            aborted.set()

    monkeypatch.setattr(Provider, "activity_ending", ending)
    monkeypatch.setattr(platforms, "idle_seconds", lambda: 5)
    monkeypatch.setattr(platforms, "locked", lambda: False)
    monkeypatch.setattr(play, "cursor_position", lambda: play.center(d.pets["evil"]))
    now = time.monotonic() + 0.1
    d.performance.live.watch(now)
    d.performance.live.watch(now + 1)
    wait(lambda: bool(seen))
    assert seen == [("Встреча с курсором", 4)]
    d.submit("Дать печенье", "both")
    wait(aborted.is_set)
    d.plan.due = 0
    d.tick()
    assert d.performance.kind == "cookie" and not d.speaker and not d.performance.motion
    monkeypatch.setattr(platforms, "locked", lambda: True)
    d.tick()
    assert not d.busy and d.performance.live.biscuit is None
    assert not d.performance.endings and not d.to_remember


def test_commands_in_both_menus_dispatch_the_right_game(desktop):
    from PySide6.QtWidgets import QPushButton

    d = desktop
    d.cfg.voice = "off"
    quick = next(b for b in d.panel.findChildren(QPushButton) if b.text() == "Команды")
    for menu in (quick.menu(), d.menu):
        # PySide invalidates the borrowed submenu wrapper when its QAction is collected.
        action = next(a for a in menu.actions() if a.text() == "Игры с сёстрами")
        games = action.menu()
        games.actions()[2].trigger()
        assert d.performance.live.game.target == "neuro"
        games.actions()[3].trigger()
        assert d.performance.live.game.target == "evil"
        games.actions()[-1].trigger()
        assert not d.busy


def windows_setup(d):
    from neuropet.ledges import Window, ledges

    d.animation.stop()
    d.second.stop()
    d.cfg.voice = "off"
    h = d.habitat
    h.edges = ledges([Window(10, 45, 210, 355, 440), Window(12, 420, 275, 760, 615)], h.areas, h.size)
    return h


@pytest.mark.parametrize(
    ("command", "kind"),
    [
        ("Сядьте на окно", "perch"),
        ("Исследуйте окна", "tour"),
        ("Устройте паркур", "parkour"),
        ("Помоги сестре", "assist"),
        ("Поиграйте в камень ножницы бумага", "rps"),
        ("Отдохните", "nap"),
    ],
)
def test_new_scenes_are_manual_in_work_mode_and_leave_live_supports(desktop, command, kind):
    d = desktop
    h = windows_setup(d)
    d.cfg.mode = "work"
    d.submit("Нейро, " + command + "!", "both")
    pair = d.performance
    assert pair.outing and pair.kind == kind and pair.outing.lead == "neuro"
    scene = pair.outing
    if kind == "nap":
        d.minds["neuro"].energy = 45
    for i, line in enumerate(pair.lines):
        pair.advance(time.monotonic(), scene.cues[i] - pair.elapsed + 0.01)
        assert d.speaker == line.who and line.ru in d.pets[line.who].bubble.text()
        if kind in ("rps", "parkour"):
            assert pair.board.isVisible()
        d.speech.finish()
    pair.advance(time.monotonic(), scene.duration)
    assert not pair.active and not pair.board and not d.speaker
    assert len(h.rides) == 2 and pair.last_kind == kind
    if kind == "nap":
        assert d.minds["neuro"].energy > 45
    for k in d.pets:
        assert h.advance(k, time.monotonic() + 3, 0.03)
        assert d.pets[k].mode == "dangle"


def test_window_follows_moves_loses_support_and_soft_lands(desktop):
    from neuropet.ledges import Window, ledges

    d = desktop
    h = windows_setup(d)
    h.edges = [e for e in h.edges if e.handle == 10]
    d.submit("Сядьте на окно", "both")
    pair = d.performance
    now = time.monotonic()
    pair.advance(now, 4)
    assert len(h.rides) == 2
    before = {k: p.pos() for k, p in d.pets.items()}
    h.edges = ledges([Window(10, 75, 225, 385, 455)], h.areas, h.size)
    pair.advance(now + 0.1, 0.1)
    assert all(p.pos() - before[k] == QPoint(30, 15) for k, p in d.pets.items())
    h.edges = []
    pair.advance(now + 0.2, 0.1)
    assert not pair.active and not h.rides and len(h.singles) == 2 and not d.speaker
    for k, p in d.pets.items():
        h.advance(k, now + 1, 0.1)
        assert p.mode == "fall"
        h.advance(k, now + 2, 2)
        assert p.geometry().bottom() == p.area().bottom()
    assert not h.singles


def test_drag_lands_on_roof_and_manual_controls_override_geometry(desktop):
    d = desktop
    h = windows_setup(d)
    d.cfg.mode = "work"
    p = d.pets["neuro"]
    p.move(100, 5)
    d.react("neuro", "drag")
    h.advance("neuro", time.monotonic(), 3)
    assert h.rides["neuro"].handle == 10 and p.y() + p.height() == 210
    p.drag = True
    assert not h.advance("neuro", time.monotonic(), 0.01) and "neuro" not in h.rides
    p.drag = False
    d.submit("Сядьте на окно", "both")
    d.performance.advance(time.monotonic(), 3)
    d.submit("Спускайтесь", "both")
    assert not h.rides and set(h.singles) == set(d.pets)
    d.submit("Не лазайте по окнам", "both")
    assert not d.cfg.windows and not h.edges and not d.panel.controls["windows"].isChecked()
    assert not Settings.load(d.root).windows
    d.submit("Устройте паркур", "both")
    assert not d.busy and "Включите площадки" in d.panel.status.text()
    d.submit("Лазайте по окнам", "both")
    assert d.cfg.windows and not d.vision.active
    d.submit("Отдохните", "both")
    d.performance.advance(time.monotonic(), 9)
    assert all(p.mode == "asleep" for p in d.pets.values())
    d.submit("Пауза", "both")
    assert d.performance.paused and not h.rides and not h.singles and not d.busy


def test_two_solo_clocks_wait_for_each_other_and_respect_modes(desktop, monkeypatch):
    d = desktop
    h = windows_setup(d)
    monkeypatch.setattr(platforms, "idle_seconds", lambda: 5)
    monkeypatch.setattr(platforms, "locked", lambda: False)
    now = time.monotonic()
    assert all(9 < due - now <= 25 for due in h.due.values())
    h.due["neuro"] = 0
    d.tick()
    assert set(h.singles) == {"neuro"} and not d.busy and not d.speaker
    h.due["evil"] = 0
    d.tick()
    assert len(h.singles) == 2 and not d.busy
    d.plan.due = 0
    d.tick()
    assert not d.busy
    for k in d.pets:
        h.advance(k, now, 120)
        assert 10 <= h.due[k] - now <= 25
    d.tick()
    assert d.performance.invitation
    d.submit("Поймайте курсор", "both")
    assert not h.rides and not h.singles and d.performance.live.game
    d.interrupt()
    for mode in ("work", "silent", "game"):
        d.cfg.mode = mode
        h.due = dict.fromkeys(d.pets, 0)
        d.tick()
        assert not h.singles and not d.busy


@pytest.mark.parametrize("decision", ["", "nap", "rps", "tour"])
def test_invitation_ends_in_refusal_counteroffer_or_acceptance(desktop, monkeypatch, decision):
    from neuropet import outings

    d = desktop
    windows_setup(d)
    pair = d.performance
    monkeypatch.setattr(outings, "propose", lambda *_: "tour")
    monkeypatch.setattr(outings, "invite", lambda who, kind, mind: outings.Invitation(who, kind, decision))
    assert pair.automatic()
    host = pair.invitation.who
    for line in pair.lines.copy():
        pair.advance(time.monotonic(), 0.1)
        assert d.speaker == line.who
        d.speech.finish()
    pair.advance(time.monotonic(), 0.1)
    assert not pair.invitation
    if decision:
        assert pair.kind == decision and pair.outing and (pair.outing.lead == host) == (decision == "tour")
    else:
        assert not d.busy and pair.last_kind == ""
    d.interrupt()
    d.cfg.invitations = False
    assert pair.automatic() and not pair.invitation and pair.kind == "tour"


def test_background_scan_is_serial_pauses_and_drops_stale_data(desktop, monkeypatch):
    from neuropet import habitat

    d = desktop
    h = windows_setup(d)
    h.native = True
    called = []

    def scan(areas, size):
        called.append((areas, size, threading.get_ident()))
        return []

    monkeypatch.setattr(habitat, "scan", scan)
    h.poll(3)
    h.poll(4)
    wait(lambda: "geometry" not in d.jobs.jobs)
    assert len(called) == 1 and called[0][2] != threading.get_ident() and not h.edges
    d.submit("Пауза", "both")
    h.poll(20)
    assert "geometry" not in d.jobs.jobs
    d.submit("Продолжайте", "both")
    h.poll(30)
    assert "geometry" in d.jobs.jobs
    d.recover()
    assert "geometry" not in d.jobs.jobs and not h.rides and not h.edges
    d.cfg.windows = False
    h.poll(31)
    assert "geometry" not in d.jobs.jobs


def test_variation_cannot_replace_fixed_rps_result_and_display_removal_stops(desktop, monkeypatch):
    d = desktop
    h = windows_setup(d)
    pair = d.performance
    d.cfg.local_model = "test"

    async def ending(self, title, script):
        assert len(script) == 4
        return [Line(line.who, "Ready", "Готова") for line in script[2:]]

    monkeypatch.setattr(Provider, "activity_ending", ending)
    d.submit("Камень, ножницы, бумага", "both")
    final = pair.lines[4:]
    wait(lambda: pair.lines[2].ru == "Готова")
    assert pair.lines[4:] == final and len(final) == 2
    pair.advance(time.monotonic(), pair.outing.start + 2.25)
    assert pair.board and all(p.mode == "rps" and p.pose_index >= 67 for p in d.pets.values())
    d.recover()
    assert not d.busy and not pair.board and not h.rides and not h.edges


def test_shrinking_a_perch_separates_pair_then_releases_one(desktop):
    from neuropet.ledges import Window, ledges

    d = desktop
    h = windows_setup(d)

    def resize(width):
        h.edges = ledges([Window(20, 50, 245, 50 + width, 475)], h.areas, h.size)

    resize(600)
    d.submit("Нейро, сядьте на окно", "both")
    pair = d.performance
    pair.advance(time.monotonic(), 4)
    resize(270)
    pair.advance(time.monotonic(), 0.05)
    assert pair.active and abs(d.pets["neuro"].x() - d.pets["evil"].x()) >= h.size
    resize(200)
    pair.advance(time.monotonic(), 0.05)
    assert not pair.active and set(h.rides) == {"neuro"}
    assert "evil" in h.singles and not h.singles["evil"].path.anchor


def test_health_shared_probe_backoff_models_and_explicit_reconnect(desktop, monkeypatch):
    from types import SimpleNamespace

    from neuropet import connections

    d = desktop
    d.animation.stop()
    d.second.stop()
    d.cfg.local_model = "saved"
    d.cfg.vision_model = "sight"
    d.cfg.vision_url = d.cfg.local_url + "/"
    replies = [None, None, None, None, None, ["sight"], ["sight", "saved"]]
    now = 100.0
    urls = []

    async def probe(api):
        urls.append(api.base)
        assert not api.cloud and not api.headers
        ids = replies.pop(0)
        if ids is None:
            raise ConnectionError
        return ids

    monkeypatch.setattr(Provider, "models", probe)
    monkeypatch.setattr(connections, "time", SimpleNamespace(monotonic=lambda: now))
    d.links.configure(d.cfg)
    for delay in (3, 10, 30, 60, 60):
        wait(lambda: not d.links.pending)
        assert d.links.unavailable(d.cfg.vision_url, "sight")
        assert "Сервер недоступен" in d.links.describe(*d.cfg.chat)
        now += delay - 0.1
        d.links.check()
        assert not d.links.pending
        now += 0.1
        d.links.check()
    wait(lambda: not d.links.pending)
    assert not d.links.unavailable(d.cfg.vision_url, "sight")
    assert "Модель недоступна" in d.links.describe(*d.cfg.chat)
    d.panel.reconnect.click()
    wait(lambda: not d.links.pending)
    assert d.cfg.local_model == "saved" and not d.cfg.cloud
    assert len(urls) == 7 and len(set(urls)) == 1 and not replies
    assert "Подключено" in d.links.describe(*d.cfg.chat)


@pytest.mark.parametrize("pause", ["stay", "manual", "hide", "locked"])
def test_vision_recovery_keeps_only_live_consent(sight, monkeypatch, pause):
    d = sight
    d.cfg.local_model = d.cfg.vision_model
    d.cfg.vision_auto = True
    d.panel.load(d.cfg)
    d.links.configure(d.cfg, False)
    d.toggle_vision()
    assert d.vision.timer.isActive() and d.can_sample(True)
    d.vision.previous = b"old"
    api = d.links.provider(*d.cfg.chat)
    d.links.report(api, ConnectionError())
    assert d.vision_waiting and not d.can_sample(True) and not d.can_sample(False)
    assert d.vision.active and not d.vision.previous and "Ожидание" in d.indicator.text()
    assert "Пауза" in d.indicator.text()
    if pause == "manual":
        d.indicator.click()
    elif pause == "hide":
        d.indicator.hide()
    elif pause == "locked":
        monkeypatch.setattr(platforms, "locked", lambda: True)

    async def models(api):
        return ["local-vlm"]

    monkeypatch.setattr(Provider, "models", models)
    d.links.check(force=True)
    wait(lambda: not d.links.pending)
    assert d.vision.active == (pause == "stay")
    assert not d.vision.previous and not d.history and not d.to_remember
    assert not d.vision_waiting and "vision" not in d.jobs.jobs
    if d.vision.active:
        assert d.can_sample(True) and "Обзор" in d.indicator.text()


def test_check_uses_synthetic_input_and_never_plays_or_samples(desktop, monkeypatch):
    d = desktop
    d.cfg.local_model = d.cfg.vision_model = "local"
    d.cfg.voice = "off"
    d.links.configure(d.cfg, False)
    d.history.append({"role": "user", "content": "private-test-message"})
    seen = []

    async def listed(api):
        return ["local"]

    async def vision(api, data, sequence):
        assert not api.cloud and data.startswith(b"\xff\xd8") and len(sequence) == 4
        seen.append("colors")
        return True

    async def reply(api, who, system, history, query, progress):
        assert not history and not api.cloud and "private-test-message" not in system + query
        seen.append("chat")
        return Line(who, "Hi", "Привет")

    monkeypatch.setattr(Provider, "models", listed)
    monkeypatch.setattr(Provider, "test_vision", vision)
    monkeypatch.setattr(Provider, "reply", reply)
    monkeypatch.setattr(d.vision, "sample", lambda *_: pytest.fail("capture"))
    monkeypatch.setattr(d.speech, "play", lambda *_: pytest.fail("playback"))
    d.panel.self_check.click()
    wait(lambda: not d.jobs.jobs)
    assert seen == ["chat", "colors"] and not d.vision.active
    assert "Движение · готово" in d.panel.check_result.text() and len(d.history) == 1


def test_caption_delayed_until_audio_and_cancelled_when_interrupted(desktop, monkeypatch):
    d = desktop
    d.cfg.voice = "cpu"
    d.cfg.local_model = "selected"
    d.cfg.pair_replies = False

    async def reply(api, who, system, history, query, progress):
        progress("Предпросмотр")
        return Line(who, "Hello", "Синхронно")

    async def render(*args):
        return Audio(wav=b"test", ms=500)

    def buffer(sound, cfg, who, caption):
        d.speech.caption = caption

    monkeypatch.setattr(Provider, "reply", reply)
    monkeypatch.setattr(d.voices, "render", render)
    monkeypatch.setattr(d.speech, "play", buffer)
    for cancel in (True, False):
        d.submit("вопрос", "evil")
        wait(lambda: d.speech.caption)
        assert not d.panel.partial.isVisible() and "Синхронно" not in d.panel.chat.toPlainText()
        if cancel:
            d.interrupt()
        d.speech.reveal()
        assert ("Синхронно" in d.panel.chat.toPlainText()) != cancel


def test_short_native_scan_failures_preserve_last_known_edges(desktop, monkeypatch):
    from neuropet import habitat

    h = windows_setup(desktop)
    before = h.edges
    h.native = True

    def fail(*args):
        raise OSError

    monkeypatch.setattr(habitat, "scan", fail)
    for index in range(3):
        h.poll(time.monotonic() + 10 * index)
        wait(lambda: "geometry" not in desktop.jobs.jobs)
        assert h.edges == (before if index < 2 else [])


def test_alpha_contact_ignores_outliers_and_preserves_position(desktop, tmp_path):
    from neuropet.motion import Frame

    d = desktop
    h = windows_setup(d)
    p = d.pets["evil"]
    n = p.size_px
    image = QImage(n, n, QImage.Format.Format_RGBA8888)
    image.fill(Qt.GlobalColor.transparent)
    for x in range(12, n - 12):
        for y in range(8, n - 6):
            image.setPixelColor(x, y, Qt.GlobalColor.red)
    image.setPixelColor(0, 0, Qt.GlobalColor.red)
    path = tmp_path / "test.png"
    assert image.save(str(path))
    for mode, direction, shift in [
        ("wall", -1, (-12, 0)),
        ("wall_hold", 1, (12, 0)),
        ("ceiling", 1, (0, -8)),
        ("sit", 1, (0, 6)),
    ]:
        p.sheet[mode] = [Pose(path)]
        p.follow(Frame((300, 300), mode, direction, 0), 10)
        assert p.contact_offset == QPoint(*shift)
        assert h.position("evil") == pytest.approx((300, 300), abs=1)
    p.release_scene()
    assert p.contact_offset.isNull()


def test_automatic_screen_check_precedes_capture_and_belongs_to_single_consent(sight, monkeypatch):
    d = sight
    d.animation.stop()
    d.second.stop()
    d.cfg.vision_auto = True
    d.panel.load(d.cfg)
    d.links.configure(d.cfg, False)
    d.toggle_vision()
    calls = []
    monkeypatch.setattr(platforms, "idle_seconds", lambda: 5)
    monkeypatch.setattr(d.panel, "isActiveWindow", lambda: False)
    monkeypatch.setattr(d.vision, "sample", lambda: calls.append("synthetic"))
    replies = [[], ["local-vlm"], ["local-vlm"], ["local-vlm"]]
    proceed = threading.Event()

    async def probe(api):
        calls.append("models")
        if len(calls) == 3:
            while not proceed.is_set():
                await asyncio.sleep(0.01)
        return replies.pop(0)

    monkeypatch.setattr(Provider, "models", probe)
    d.vision.timer.timeout.emit()
    wait(lambda: not d.links.pending)
    assert d.vision_waiting and calls == ["models"]
    d.vision.timer.timeout.emit()
    assert not d.links.pending
    d.reconnect()
    wait(lambda: not d.links.pending)
    assert not d.vision_waiting and calls == ["models"] * 2
    d.vision.timer.timeout.emit()
    d.vision.pause()
    process_for(20)
    d.toggle_vision()
    proceed.set()
    assert d.vision.active, d.panel.status.text()
    wait(lambda: not d.links.pending)
    assert d.vision.active and calls == ["models"] * 3, (d.panel.status.text(), calls)
    assert d.can_sample(False), (d.busy, d.vision_waiting, d.cfg.vision_auto, d.jobs.jobs)
    d.vision.timer.timeout.emit()
    wait(lambda: not d.links.pending)
    assert calls == ["models"] * 4 + ["synthetic"]
