import asyncio
import io
import json
import wave

import httpx
import pytest
from PySide6.QtCore import QPoint, QRect
from PySide6.QtGui import QImage

from neuropet.ai import Provider
from neuropet.assets import Pack
from neuropet.desktop import fit, workarea
from neuropet.dialogue import Initiative, Mind, parse_line, recipient, response
from neuropet.media import changed, thumbnail
from neuropet.speech import Voices
from neuropet.state import LOCAL, Memory, Settings, endpoint


def test_settings(tmp_path):
    cfg = Settings(local_model="Проверка", language_en=True, positions={"evil": [100, -123]})
    cfg.save(tmp_path)
    assert Settings.load(tmp_path) == cfg
    assert "secret" not in (tmp_path / "settings.json").read_text(encoding="utf-8")
    (tmp_path / "settings.json").write_text('{"local_url":"https://example.com"}')
    assert Settings.load(tmp_path) == Settings()


@pytest.mark.parametrize(
    "url",
    [
        "https://example.com",
        "http://localhost.example.com/v1",
        "file:///tmp/1",
        "https://127.0.0.1@outside",
        "http://localhost?secret=111",
        "http://192.168.10.2",
    ],
)
def test_local_boundary(url):
    with pytest.raises(ValueError):
        endpoint(url)


def test_scoped_memory(tmp_path):
    db = tmp_path / "memory.sqlite"
    m = Memory(db)
    assert m.add("both", "name", "Меня зовут Вова")
    assert m.add("both", "name", "Меня зовут Женя")
    assert m.all()[0]["review"]
    assert m.recall("evil", "имя") == ["Меня зовут Вова"]
    m.edit(m.all()[0]["id"], "Меня зовут Женя")
    assert len(m.all()) == 1
    assert m.add("neuro", "like", "Люблю чай")
    assert not m.add("neuro", "like", "люблю ЧАй!")
    assert not m.add("both", "fact", "мой пароль hunter")
    assert not m.add("both", "fact", "мой номер 1234 5678 9012 3456")
    assert m.add("neuro", "dislike", "Не люблю чай")
    assert m.all()[0]["review"]
    m.save_bond("evil", 59, 45)
    m.db.close()
    m = Memory(db)
    assert m.bond("evil") == (59, 45)
    assert m.recall("evil", "чай") == ["Меня зовут Женя"]
    assert "Люблю чай" in m.recall("neuro", "чай")
    m.remove(m.all()[1]["id"])
    assert "Люблю чай" not in m.recall("neuro", "чай")
    m.remove(None)
    assert not m.all()
    m.db.close()


def test_stopping_and_addressing():
    assert recipient("Эвил, привет", "neuro") == "evil"
    assert recipient("Neuro! hi", "evil") == "neuro"
    m = Mind()
    m.event("drag")
    assert m.irritation > 0
    m.tick(200)
    assert m.boredom and not m.irritation
    plan = Initiative()
    for _ in range(50):
        plan.start()
        turns = list(iter(plan.next, None))
        assert 3 <= len(turns) <= 8
        assert all(t.en and t.ru and t.who != turns[i - 1].who for i, t in enumerate(turns) if i)
    plan.reset(100, Settings())
    assert 120 <= plan.due <= 140 and plan.next() is None


def test_json():
    text = '{"character":"evil","speech_en":"What?","subtitle_ru":"Что?","action":"run_shell"}'
    assert parse_line("evil", text).action == "idle"
    assert not parse_line("neuro", text)
    assert not parse_line("evil", text.replace("What?", "Привет!"))
    assert not parse_line("evil", text.replace("Что?", "Hello"))
    assert parse_line("evil", "<think>{}</think>\n" + text).en == "What?"


def test_api_stream_and_retry(monkeypatch):
    logs = []
    partial = []

    def handler(request):
        if request.method == "GET":
            assert request.url.path == "/v1/models"
            return httpx.Response(200, json={"data": [{"id": "local"}]})
        assert request.url.path == "/v1/chat/completions"
        logs.append(json.loads(request.content))
        if len(logs) == 1:
            return httpx.Response(200, json={"choices": [{"message": {"content": "broken"}}]})
        lines = []
        for delta in ('{"speech_en":"Hey!","subtitle_ru":"При', 'вет!"}'):
            lines.append("data: " + json.dumps({"choices": [{"delta": {"content": delta}}]}) + "\n\n")
        return httpx.Response(
            200, text="".join(lines) + "data: [DONE]\n\n", headers={"content-type": "text/event-stream"}
        )

    p = Provider(LOCAL, "local")
    monkeypatch.setattr(p, "client", lambda: httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    assert asyncio.run(p.models()) == ["local"]
    line = asyncio.run(p.reply("evil", "test", [], "hello", partial.append))
    assert line.ru == "Привет!" and partial == ["При", "Привет!"]
    assert len(logs) == 2 and len(logs[1]["messages"]) == 4


def test_cloud_vision_and_audio_are_local_only():
    p = Provider("https://example.org/v1", "cloud", cloud=True, key="unused")
    for task in (p.see(b"frame", "evil"), p.extract(["hello"]), p.transcribe(b"test")):
        with pytest.raises(ValueError):
            asyncio.run(task)


@pytest.mark.parametrize("stream", [True, False])
def test_local_completion_compatibility_and_truncated_voice(monkeypatch, stream):
    sent = []

    def handler(request):
        body = json.loads(request.content)
        sent.append(body)
        if len(sent) == 1:
            return httpx.Response(422, json={"error": "unsupported parameter"})
        if len(sent) == 2:
            if stream:
                data = {
                    "choices": [{"delta": {"reasoning_content": "internal"}, "finish_reason": "length"}]
                }
                return httpx.Response(
                    200,
                    headers={"content-type": "text/event-stream"},
                    text="data: " + json.dumps(data) + "\n\ndata: [DONE]\n\n",
                )
            return httpx.Response(
                200, json={"choices": [{"message": {"content": None}, "finish_reason": "length"}]}
            )
        return httpx.Response(
            200, json={"choices": [{"message": {"content": '{"speech_en":"Hi!","subtitle_ru":"Привет!"}'}}]}
        )

    p = Provider(LOCAL, "test")
    monkeypatch.setattr(p, "client", lambda: httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    output = asyncio.run(p.reply("neuro", "test", [], "hello", print if stream else None))
    assert output.en == "Hi!"
    assert sent[0]["chat_template_kwargs"] == {"enable_thinking": False}
    assert sent[0]["response_format"] == {"type": "json_object"}
    assert "chat_template_kwargs" not in sent[1] and "response_format" not in sent[1]
    assert sent[2]["max_tokens"] > sent[1]["max_tokens"]
    assert sent[0]["messages"] == sent[2]["messages"] and len(sent) == 3


def test_cloud_has_no_local_voice_options(monkeypatch):
    def handler(request):
        body = json.loads(request.content)
        assert "chat_template_kwargs" not in body and "response_format" not in body
        assert body["max_tokens"] == 450
        return httpx.Response(
            200, json={"choices": [{"message": {"content": "ok"}, "finish_reason": "length"}]}
        )

    p = Provider("https://example.org/v1", "test", cloud=True)
    monkeypatch.setattr(p, "client", lambda: httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    assert asyncio.run(p.complete([{"role": "user", "content": "test"}])) == "ok"


def test_automemory_filter(monkeypatch):
    p = Provider(LOCAL, "m")

    async def complete(messages):
        assert "пароль" not in messages[1]["content"]
        return '{"facts":[{"kind":"name","text":"Аня"},{"kind":"fact","text":"token: sk-12345678901"}]}'

    monkeypatch.setattr(p, "complete", complete)
    assert asyncio.run(p.extract(["мой пароль секретный", "меня зовут Аня"])) == [
        ("name", "Аня"),
        ("fact", ""),
    ]


def test_positions_and_change_detection(qt):
    left = QRect(-1920, 0, 1920, 1080)
    top = QRect(0, 0, 3440, 1440)
    lower = QRect(749, 1440, 1920, 1080)
    assert workarea(QPoint(-300, 350), [top, left]) == left
    assert workarea(QPoint(750, 1580), [top, lower]) == lower
    assert fit(-200, 2000, 120, 120, lower) == QPoint(749, 2000)
    img = QImage(500, 400, QImage.Format.Format_RGB32)
    img.fill(0xFF000000)
    x = thumbnail(img)
    assert changed(b"", x) and not changed(x, x)
    img.fill(0xFFFFFFFF)
    assert changed(x, thumbnail(img))


def voice_wave():
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setparams((1, 2, 16000, 0, "NONE", ""))
        w.writeframes(b"\x00\x01" * 16000)
    return buf.getvalue()


def test_pack_and_voice_routing(tmp_path, monkeypatch, qt):
    folder = tmp_path / "img/Neuron"
    folder.mkdir(parents=True)
    (folder / "conf").mkdir()
    (folder / "shime1.png").touch()
    (folder / "conf/actions.xml").write_text(
        '<Root xmlns="urn:pet"><Action Name="Stand"><Animation>'
        '<Pose Image="/shime1.png" ImageAnchor="15,31" Duration="2"/>'
        '<Pose Image="/../../secret.png" Duration="6"/></Animation></Action></Root>'
    )
    (tmp_path / "secret.png").touch()
    base = tmp_path / "voice/en"
    base.mkdir(parents=True)
    line = response("neuro", "preview")
    (base / "test.wav").write_bytes(voice_wave())
    (base / "manifest.tsv").write_text(f"Neuron\t{line.en}\ttest.wav\nEviling\toops\t../../oops.wav\n")
    (tmp_path / "oops.wav").touch()
    pack = Pack(str(tmp_path))
    poses = pack.sprites["neuro"]["idle"]
    assert len(poses) == 1 and poses[0].anchor == (15, 31) and poses[0].ms == 80
    assert not pack.clips["evil"] and pack.reference("neuro", "").text == line.en
    voices = Voices()
    c = Settings(voice="gpu")
    calls = []

    async def request(mode, *args):
        calls.append(mode)
        if mode == "gpu":
            raise RuntimeError("oom")
        return voice_wave()

    monkeypatch.setattr(voices, "_request", request)

    async def run():
        res = await voices.render(line, pack, c)
        assert not calls and res.source == "Запись" and res.ms == 1000 and max(res.levels) > 0
        res = await voices.render(response("evil", "hello"), pack, c)
        assert calls == ["gpu", "cpu"] and res.source == "GPU → CPU"
        await voices.close()
        c.voice = "cpu"
        await voices.render(line, Pack(""), c, private=True)
        assert not voices.cache
        await voices.close()

    asyncio.run(run())


def test_absent_engine():
    result = asyncio.run(Voices().render(response("evil", "hello"), Pack(""), Settings(voice="gpu")))
    assert not result.wav and "CPU" in result.source and "GPU" in result.source


def test_addressing_both_characters_and_topic_rotation():
    from neuropet.dialogue import ALIASES, TOPICS

    for greeting in ("Эвил и Нейро, привет", "Neuro & Evil, привет", "Сёстры, привет", "Девочки, привет"):
        assert recipient(greeting, "neuro") == "both"
        assert ALIASES.sub("", greeting) == "привет"
    assert recipient("Нейро, что думает Evil?", "evil") == "neuro"
    plan = Initiative()
    assert {plan.fresh_topic() for _ in TOPICS} == set(TOPICS)
    minds = {"neuro": Mind(), "evil": Mind()}
    assert plan.lead(minds) != plan.lead(minds)
    plan.start(first="evil")
    assert plan.next().who == "evil"
    assert plan.next().who == "neuro"


def test_cancel_drains_reply_preserves_priority_and_never_queues_lite(tmp_path, monkeypatch):
    from neuropet.assets import Clip
    from neuropet.dialogue import Line

    pack, cfg = Pack(""), Settings(profile="quality", allow_cpu=True)
    voices = Voices()
    path = tmp_path / "test.wav"
    path.write_bytes(voice_wave())
    pack.clips["evil"]["Clip"] = Clip(path, "Clip")
    calls = []

    async def run():
        busy, release = asyncio.Event(), asyncio.Event()

        async def make(mode, pack, cfg, who, text):
            calls.append(text)
            if text == "Old":
                busy.set()
                await release.wait()
            return voice_wave()

        monkeypatch.setattr(voices, "_request", make)

        def start(text, name):
            return asyncio.create_task(voices.render(Line("evil", text, "Тест"), pack, cfg), name=name)

        old = start("Old", "scene_variant")
        await busy.wait()
        old.cancel()
        late = start("Later", "scene_variant")
        scene = start("Next", "scene_audio")
        user = start("Chat", "tts")
        sound = await asyncio.wait_for(start("Clip", "tts"), 1)
        assert sound.source == "Запись" and calls == ["Old"]
        release.set()
        with pytest.raises(asyncio.CancelledError):
            await old
        await asyncio.gather(user, scene, late)
        assert calls == ["Old", "Chat", "Next", "Later"]
        assert voices.loaded_voices == {"evil"}
        assert all(key[1] != "Old" for key in voices.cache)
        assert not voices.waiters and not voices.inflight
        await voices.close()

    asyncio.run(run())


def test_stop_can_interrupt_a_slow_warmup_and_revoke(monkeypatch):
    voices = Voices()

    async def run():
        started = asyncio.Event()

        async def slow(*args):
            started.set()
            await asyncio.sleep(90)

        monkeypatch.setattr(voices, "_request", slow)
        pending = asyncio.create_task(voices.warm(Pack(""), Settings(profile="quality", allow_cpu=True)))
        await started.wait()
        await asyncio.wait_for(voices.close(), 1)
        with pytest.raises(asyncio.CancelledError):
            await pending
        assert not voices.occupied and not voices.loaded_voices

    asyncio.run(run())


def test_loopback_pool_does_not_share_clients_with_other_servers_or_cloud():
    from neuropet.ai import LocalClients

    async def run():
        pool = LocalClients()
        a, b = Provider(LOCAL, "a"), Provider(LOCAL, "b", vision_timeout=220)
        cloud = Provider("https://example.invalid", "cloud", cloud=True, key="secret")
        a.pool = b.pool = cloud.pool = pool
        async with a.connection() as chat, b.connection() as vision, cloud.connection() as private:
            assert chat is vision and chat is not private
            assert "authorization" not in chat.headers
            assert await pool.get("http://127.0.0.1:12/v1") is not chat
        assert private.is_closed and not chat.is_closed
        await pool.close()
        assert chat.is_closed

    asyncio.run(run())
