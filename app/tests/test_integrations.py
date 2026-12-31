import asyncio
import hashlib
import sys
import zipfile
from pathlib import Path

import pytest

from neuropet import addon, speech
from neuropet.assets import Pack, discover
from neuropet.dialogue import Initiative, response
from neuropet.recordings import DIALOGUES, QUIPS, Recordings
from neuropet.speech import Voices
from neuropet.state import Settings


def test_discovery_and_lite_recordings(tmp_path, monkeypatch):
    folder = tmp_path / "NeuroPet_lite/NeuroPet"
    assert not discover(tmp_path)
    for name in ("Eviling", "Neuron"):
        (folder / "img" / name).mkdir(parents=True)
        (folder / "voice/en" / name).mkdir(parents=True)
    assert discover(tmp_path) == str(folder)
    base = folder / "voice/en"
    rows = []
    for i, (stem, _) in enumerate(DIALOGUES[0] + [QUIPS["neuro"]["hello"]]):
        who = "Eviling" if i % 2 else "Neuron"
        (base / who / (stem + ".m4a")).touch()
        rows.append(f"{who}\tTest {i}\t{who}/{stem}.wav")
    (base / "manifest.tsv").write_text("\n".join(rows))
    pack = Pack(str(folder))
    records = Recordings(pack)
    assert len(records.scenes) == 1
    plan = Initiative()
    plan.start(records.scenes)
    assert [line.en for line in iter(plan.next, None)] == ["Test 0", "Test 1", "Test 2", "Test 3"]
    assert records.event("evil", "hello") == response("evil", "hello")
    line = records.event("neuro", "hello")
    assert line.ru == QUIPS["neuro"]["hello"][1]
    monkeypatch.setattr(speech.shutil, "which", lambda _: None)
    result = asyncio.run(Voices().render(line, pack, Settings()))
    assert result.file.suffix == ".m4a" and result.file.is_file()


def test_addon_matches_original():
    rows = Path(__file__).resolve().parents[2] / "source/resources/parts.tsv"
    line = next(s for s in rows.read_text(encoding="utf-8-sig").splitlines() if s.startswith("VOICE\t"))
    _, _, _, size, total, digest, urls = line.split("\t")
    assert (int(size), int(total), digest) == (addon.SIZE, addon.UNPACKED, addon.DIGEST)
    assert addon.URL in urls.split()


def test_voice_install_requires_matching_archive(tmp_path, monkeypatch):
    archive = tmp_path / "addon.zip"
    with zipfile.ZipFile(archive, "w") as z:
        z.writestr("voice_engine/cpu_voice/bert.onnx", b"fake")
        z.writestr("voice_engine/python/python.exe", b"fake")
    monkeypatch.setattr(addon, "SIZE", archive.stat().st_size)
    monkeypatch.setattr(addon, "UNPACKED", 8)
    with pytest.raises(ValueError):
        addon.install(archive, tmp_path)
    assert not (tmp_path / "voice_engine").exists()
    monkeypatch.setattr(addon, "DIGEST", hashlib.sha256(archive.read_bytes()).hexdigest())
    target = addon.install(archive, tmp_path)
    assert (target / "cpu_voice/bert.onnx").read_bytes() == b"fake"
    with pytest.raises(ValueError):
        addon.install(archive, tmp_path)


def test_worker_permissions_lifecycle_and_low_memory(tmp_path, monkeypatch):
    root = tmp_path / "voice_engine/cpu_voice"
    root.mkdir(parents=True)
    for f in ("neuro.npz", "bert.onnx"):
        (root / f).touch()
    worker = tmp_path / "stub.py"
    worker.write_text(
        "import sys,base64,json,wave,io\n"
        "for raw in sys.stdin.buffer:\n"
        " data=json.loads(raw)\n"
        " assert sys.argv[1]=='cpu' and data['who']=='neuro'\n"
        " b=io.BytesIO()\n"
        " with wave.open(b,'wb') as w:\n"
        "  w.setparams((1,2,16000,0,'NONE',''))\n"
        "  w.writeframes(bytes(32000))\n"
        " print(json.dumps({'wav':base64.b64encode(b.getvalue()).decode()}),flush=True)\n"
    )
    monkeypatch.setattr(speech, "WORKER", worker)
    pack = Pack(str(tmp_path))
    cfg = Settings(cpu_python=sys.executable)
    voices = Voices()
    line = response("neuro", "hello")

    async def limited():
        return 800

    monkeypatch.setattr(speech, "gpu_free_mb", limited)

    async def run():
        blocked = await voices.render(line, pack, cfg)
        assert not blocked.wav and voices.process is None
        cfg.allow_cpu = True
        cfg.voice = "gpu"
        cfg.gpu_python = sys.executable
        cfg.gpu_model = str(tmp_path)
        monkeypatch.setattr(pack, "reference", lambda *_: True)
        try:
            result = await voices.render(line, pack, cfg)
            assert result.source == "GPU → CPU" and result.ms == 1000
            process = voices.process
            assert voices.timeout("cpu", "neuro", False) == speech.SPEECH_TIMEOUT
            assert voices.timeout("cpu", "evil", False) == speech.CPU_START_TIMEOUT
            cfg.voice = "cpu"
            assert (await voices.render(line, pack, cfg)).ms == 1000
            assert process is voices.process
        finally:
            await voices.close()
        assert process.returncode is not None
        assert voices.timeout("cpu", "neuro", False) == speech.CPU_START_TIMEOUT

    asyncio.run(run())


def test_slow_initial_cpu_request_allows_time_for_loading(monkeypatch):
    seen = []
    original_wait = asyncio.wait_for

    async def record_wait(task, timeout):
        seen.append(timeout)
        return await original_wait(task, timeout)

    monkeypatch.setattr(asyncio, "wait_for", record_wait)
    voices = Voices()

    async def failed_request(*args):
        raise TimeoutError

    monkeypatch.setattr(voices, "_request", failed_request)
    result = asyncio.run(voices.render(response("neuro", "hello"), Pack(""), Settings()))
    assert seen == [180]
    assert "нет ответа за 180 с" in result.source


def test_bad_language_output_provides_diagnosis():
    from neuropet.dialogue import Line

    result = asyncio.run(Voices().render(Line("evil", "", "Привет"), Pack(""), Settings()))
    assert not result.wav and "английскую фразу" in result.source


def test_separate_interactive_build_discovers_local_assets(tmp_path, monkeypatch):
    from neuropet import platforms

    for name in ("Neuron", "Eviling"):
        (tmp_path / "NeuroPet/img" / name).mkdir(parents=True)
    monkeypatch.setattr(platforms.sys, "frozen", True, raising=False)
    for folder in ("app/dist", "app/dist/interactions", "app/dist/activities"):
        monkeypatch.setattr(platforms.sys, "executable", str(tmp_path / folder / "NeuroPet/NeuroPet.exe"))
        assert discover(*platforms.resource_roots()) == str(tmp_path / "NeuroPet")


def test_only_authorised_quality_cpu_worker_stays_warm(tmp_path, monkeypatch):
    root = tmp_path / "voice_engine/cpu_voice"
    root.mkdir(parents=True)
    for name in ("neuro.npz", "evil.npz", "bert.onnx"):
        (root / name).touch()
    worker = tmp_path / "warm.py"
    worker.write_text(
        "import sys,json\n"
        "for raw in sys.stdin.buffer:\n"
        " q=json.loads(raw)\n"
        " assert set(q)=={'op','who'} and q['op']=='warm' and sys.argv[1]=='cpu'\n"
        " print(json.dumps({'ready':q['who']}),flush=True)\n"
    )
    monkeypatch.setattr(speech, "WORKER", worker)
    cfg = Settings(cpu_python=sys.executable)
    voices, pack = Voices(), Pack(str(tmp_path))

    async def run():
        try:
            for profile, voice, allow in [
                ("balanced", "cpu", True),
                ("quality", "gpu", True),
                ("quality", "cpu", False),
                ("quality", "off", True),
            ]:
                cfg.profile, cfg.voice, cfg.allow_cpu = profile, voice, allow
                await voices.warm(pack, cfg)
                assert voices.process is None
            cfg.voice = "cpu"
            await voices.warm(pack, cfg)
            proc = voices.process
            assert voices.loaded_voices == {"neuro", "evil"} and voices.idle is None
            await voices.warm(pack, cfg)
            assert voices.process is proc and proc.returncode is None and not voices.cache
        finally:
            await voices.close()
        assert proc.returncode is not None and not voices.loaded_voices

    asyncio.run(run())
