import asyncio
import json
from types import SimpleNamespace

import httpx
import pytest
from PySide6.QtCore import QPoint, QRect, Qt
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtTest import QTest

from neuropet import media
from neuropet.ai import Provider, vision_error
from neuropet.media import Vision, jpeg, mask_windows, region_for, screen_id, vision_test_image
from neuropet.observation import Reactions, parse_observation, screen_question
from neuropet.state import LOCAL, Settings
from neuropet.ui import AreaPicker


@pytest.mark.parametrize(
    ("text", "question"),
    [
        ("Эвил, посмотри на экран, что выделено?", "что выделено?"),
        ("Девочки, посмотрите!", ""),
        ("что я делаю?", "что я делаю?"),
        ("Нейро, что ты видишь на моём экране?", "что ты видишь на моём экране?"),
        ("посмотришь кино со мной?", None),
        ("как включить обзор экрана?", None),
    ],
)
def test_screen_question(text, question):
    assert screen_question(text) == question


def test_observation_filter_and_cooldowns():
    raw = {"speech_en": "A game!", "subtitle_ru": "Игра!", "activity": "game", "action": "sleep"}
    for fields in ({"skip": True}, {"sensitive": True}, {"subtitle_ru": "Здесь пароль!"}):
        assert parse_observation("neuro", json.dumps(raw | fields)) is None
    with pytest.raises(ValueError):
        parse_observation("evil", "plain text")
    game = parse_observation("neuro", json.dumps(raw))
    other = parse_observation("evil", json.dumps(raw | {"activity": "execute"}))
    assert game.line.action == "jump" and other.line.action == "idle"
    r = Reactions()
    assert r.speaker("both") == "neuro" and r.speaker("evil") == "evil"
    assert r.accept(game, 0, 120, False)
    assert r.speaker("both") == "evil"
    assert not r.accept(other, 119, 120, False)
    assert not r.accept(game, 240, 120, False)
    assert r.accept(game, 300, 120, False)
    assert r.accept(other, 301, 120, True)
    r.clear()
    assert r.ready(302, 120) and not r.last_activity and not r.last_who


def test_vision_probe_matches_order_and_rejects_cloud(monkeypatch, qt):
    jpeg, colors = vision_test_image()
    assert QImage.fromData(jpeg).width() == 384 and len(set(colors)) == 4
    local = Provider(LOCAL, "local")
    results = iter([colors[::-1], colors])

    async def complete(messages):
        assert len(messages) == 2
        assert messages[1]["content"][1]["image_url"]["url"].startswith("data:image/jpeg;base64,")
        return json.dumps({"colors": next(results)})

    monkeypatch.setattr(local, "complete", complete)
    assert not asyncio.run(local.test_vision(jpeg, colors))
    assert asyncio.run(local.test_vision(jpeg, colors))
    remote = Provider("https://example.invalid", "remote", cloud=True)
    with pytest.raises(ValueError):
        asyncio.run(remote.see(jpeg, "evil", "Что тут?"))


@pytest.mark.parametrize(
    "width,height,limit,expected",
    [
        (1920, 1080, 768, (768, 432)),
        (1080, 1920, 1280, (720, 1280)),
        (384, 256, 768, (384, 256)),
    ],
)
def test_vision_frame_limit_respects_aspect_ratio_and_small_regions(qt, width, height, limit, expected):
    image = QImage(width, height, QImage.Format.Format_RGB32)
    image.fill(Qt.GlobalColor.red)
    decoded = QImage.fromData(jpeg(image, limit))
    assert (decoded.width(), decoded.height()) == expected


def test_image_deadline_includes_retry_and_does_not_change_chat(monkeypatch, tmp_path):
    (tmp_path / "settings.json").write_text('{"capture_interval": 60}', encoding="utf-8")
    cfg = Settings.load(tmp_path)
    assert cfg.vision_timeout == 180 and cfg.capture_interval == 60 and cfg.vision_max_edge == 768
    api = Provider(LOCAL, "local", vision_timeout=240)
    limits, reads = [], []
    real_timeout = asyncio.timeout
    make_client = httpx.AsyncClient

    def deadline(seconds):
        limits.append(seconds)
        return real_timeout(seconds)

    async def transport(request):
        timeouts = request.extensions["timeout"]
        reads.append((timeouts["read"], timeouts["connect"]))
        if len(reads) == 1:
            return httpx.Response(422)
        answer = json.dumps({"colors": ["red"]})
        return httpx.Response(200, json={"choices": [{"message": {"content": answer}}]})

    monkeypatch.setattr(asyncio, "timeout", deadline)
    monkeypatch.setattr(
        httpx,
        "AsyncClient",
        lambda **kwargs: make_client(transport=httpx.MockTransport(transport), **kwargs),
    )
    assert asyncio.run(api.test_vision(b"artificial", ["red"]))
    asyncio.run(api.complete([{"role": "user", "content": "hello"}]))
    assert limits == [240, 46]
    assert reads == [(240, 4), (240, 4), (30, 4)]


def test_vision_timeout_reports_origin_without_server_content():
    assert "180 с" in vision_error(TimeoutError(), 180)
    assert "290 с" in vision_error(httpx.ReadTimeout("private"), 290)
    response = httpx.Response(504, request=httpx.Request("POST", LOCAL))
    with pytest.raises(httpx.HTTPStatusError) as error:
        response.raise_for_status()
    message = vision_error(error.value, 180)
    assert "504" in message and "180" not in message and LOCAL not in message


def test_picker_drag_and_cancel(qt):
    picker = AreaPicker(qt.primaryScreen())
    picker.show()
    qt.processEvents()
    QTest.mousePress(picker, Qt.MouseButton.LeftButton, pos=QPoint(10, 10))
    QTest.mouseRelease(picker, Qt.MouseButton.LeftButton, pos=QPoint(25, 30))
    assert picker.isVisible()
    QTest.mousePress(picker, Qt.MouseButton.LeftButton, pos=QPoint(209, 119))
    QTest.mouseRelease(picker, Qt.MouseButton.LeftButton, pos=QPoint(10, 20))
    assert picker.result() and picker.selection == QRect(10, 20, 200, 100)
    picker.show()
    QTest.keyClick(picker, Qt.Key.Key_Escape)
    assert not picker.isVisible() and not picker.result()


def test_private_mask_on_scaled_display_with_negative_origin(qt):
    image = QImage(300, 150, QImage.Format.Format_RGB32)
    image.setDevicePixelRatio(1.5)
    image.fill(Qt.GlobalColor.white)
    region = QRect(-500, 300, 200, 100)
    assert mask_windows(image, region, [QRect(-400, 290, 180, 90)])
    assert image.pixelColor(130, 70).name() == "#ffffff"
    assert image.pixelColor(160, 70).name() == "#21252c"
    assert image.pixelColor(160, 140).name() == "#ffffff"
    assert not mask_windows(image, region, [QRect(-500, 300, 100, 100), QRect(-400, 300, 100, 100)])


def test_vision_only_grabs_permitted_region(monkeypatch, qt):
    vision = Vision()
    grabs = []
    geometry = QRect(-1200, 50, 1200, 800)

    def grab(*args):
        grabs.append(args)
        pixmap = QPixmap(300, 150)
        pixmap.fill(Qt.GlobalColor.red)
        return pixmap

    screen = SimpleNamespace(
        name=lambda: "left",
        manufacturer=lambda: "test",
        serialNumber=lambda: "1",
        size=geometry.size,
        geometry=lambda: geometry,
        devicePixelRatio=lambda: 1.5,
        grabWindow=grab,
    )
    monkeypatch.setattr(
        media, "QGuiApplication", SimpleNamespace(screens=lambda: [screen], platformName=lambda: "test")
    )
    monkeypatch.setattr(media.platforms, "locked", lambda: False)
    monitor = screen_id(screen)
    area = {"monitor": monitor, "size": [1200, 800], "scale": 1.5, "box": [500, 30, 200, 100]}
    for change in (
        {"monitor": "other"},
        {"size": [1000, 800]},
        {"scale": 1},
        {"box": [1100, 30, 200, 100]},
        {"box": [0, -1, 200, 200]},
        {"box": [0, 0, 20, 50]},
        {"box": [0, 0, 200, "100"]},
    ):
        assert region_for(screen, area | change).isEmpty()
        assert not vision.start(monitor, 10, area | change)
    assert not vision.sample(True) and not grabs
    assert vision.start(monitor, 10, area, automatic=False)
    assert not vision.sample() and not grabs and not vision.timer.isActive()
    assert vision.sample(True) and grabs == [(0, 500, 30, 200, 100)]
    assert vision.start(monitor, 10, area, automatic=True)
    vision.windows = lambda: [QRect(-700, 80, 80, 100)]
    image = QImage.fromData(vision.sample())
    assert image.width() == 300 and image.pixelColor(200, 50).red() > 230
    assert image.pixelColor(50, 50).red() < 60
    assert not vision.sample() and vision.sample(True)
    vision.windows = lambda: [geometry]
    assert not vision.sample(True) and vision.obscured
    screen.devicePixelRatio = lambda: 1.25
    before = len(grabs)
    assert not vision.sample(True) and not vision.active
    assert not vision.previous and not vision.timer.isActive() and len(grabs) == before
