"""Local-only speech queue. One warm, disposable child for each active backend."""

from __future__ import annotations

import asyncio
import base64
import io
import json
import os
import re
import shutil
import subprocess
import sys
import time
import wave
from array import array
from collections import OrderedDict
from contextlib import asynccontextmanager
from dataclasses import dataclass, replace
from pathlib import Path

from .assets import Pack
from .dialogue import Line
from .state import Settings

HIDDEN = {"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {}
ROOT = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[1]))
WORKER = ROOT / "workers/speech.py"
CORE = ROOT / "tts" if getattr(sys, "frozen", False) else ROOT.parent / "source/package/tts"
CPU_START_TIMEOUT = 180
SPEECH_TIMEOUT = 32


@dataclass(frozen=True)
class Audio:
    wav: bytes = b""
    source: str = "Без звука"
    ms: int = 0
    levels: tuple = ()
    file: Path | None = None
    queue_ms: int = 0
    render_ms: int = 0


def audio(data: bytes, source: str) -> Audio:
    with wave.open(io.BytesIO(data)) as w:
        rate = w.getframerate()
        if w.getsampwidth() != 2 or rate <= 0 or w.getnframes() <= 0:
            raise ValueError("Empty audio")
        length = round(1000 * w.getnframes() / rate)
        levels = []
        while buf := w.readframes(max(1, rate // 30)):
            samples = array("h", buf)
            levels.append(min(1, sum(abs(i) for i in samples) / max(1, len(samples)) / 1650))
    return Audio(data, source, length, tuple(levels))


async def decode(path: Path) -> bytes:
    if path.suffix.lower() == ".wav":
        data = await asyncio.to_thread(path.read_bytes)
        with wave.open(io.BytesIO(data)) as w:
            if w.getsampwidth() == 2 and w.getnchannels() == 1:
                return data
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise FileNotFoundError("FFmpeg")
    proc = await asyncio.create_subprocess_exec(
        ffmpeg,
        "-v",
        "error",
        "-nostdin",
        "-protocol_whitelist",
        "file,pipe",
        "-i",
        str(path),
        "-vn",
        "-ac",
        "1",
        "-ar",
        "24000",
        "-t",
        "30",
        "-f",
        "s16le",
        "pipe:1",
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
        **HIDDEN,
    )
    try:
        pcm, _ = await asyncio.wait_for(proc.communicate(), 10)
    finally:
        if proc.returncode is None:
            proc.kill()
            await proc.wait()
    if not pcm or proc.returncode:
        raise ValueError("Decode error")
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setparams((1, 2, 24000, 0, "NONE", ""))
        w.writeframes(pcm)
    return buf.getvalue()


async def recording(path: Path, label: str = "Запись") -> Audio:
    try:
        return audio(await decode(path), label)
    except (OSError, ValueError, wave.Error, EOFError, TimeoutError):
        if not path.is_file():
            raise
        # Qt can also play compressed clips without an external ffmpeg executable.
        return Audio(source=label + " · Qt", ms=30000, file=path)


async def gpu_free_mb() -> int | None:
    command = shutil.which("nvidia-smi")
    if not command:
        return None
    try:
        proc = await asyncio.create_subprocess_exec(
            command,
            "--id=0",
            "--query-gpu=memory.free",
            "--format=csv,noheader,nounits",
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
            **HIDDEN,
        )
        try:
            data, _ = await asyncio.wait_for(proc.communicate(), 2)
            return int(data)
        finally:
            if proc.returncode is None:
                proc.kill()
                await proc.wait()
    except (OSError, TimeoutError, ValueError):
        return None


class LowMemory(Exception):
    pass


class EngineError(Exception):
    """Only transport an error type, never the text or a user's file paths."""


class Voices:
    def __init__(self):
        self.gate = asyncio.Condition()
        self.waiters: list[tuple[int, int]] = []
        self.serial = 0
        self.occupied = False
        self.inflight: asyncio.Task | None = None
        self.process = None
        self.identity = None
        self.cache = OrderedDict()
        self.gpu_retry = 0
        self.idle = None
        self.loaded_voices: set[str] = set()

    async def _stop(self):
        if self.idle:
            self.idle.cancel()
            self.idle = None
        proc, self.process = self.process, None
        self.identity = None
        self.loaded_voices.clear()
        if proc and proc.returncode is None:
            try:
                proc.kill()
            except ProcessLookupError:
                pass
            await proc.wait()

    @asynccontextmanager
    async def slot(self, priority: int):
        """One pipe, FIFO within each priority. Never preempt a partially read reply."""
        self.serial += 1
        ticket = (priority, self.serial)
        async with self.gate:
            self.waiters.append(ticket)
            try:
                await self.gate.wait_for(lambda: not self.occupied and ticket == min(self.waiters))
                self.occupied = True
            finally:
                self.waiters.remove(ticket)
                self.gate.notify_all()
        try:
            yield
        finally:
            async with self.gate:
                self.occupied = False
                self.gate.notify_all()

    async def close(self):
        if self.inflight:
            self.inflight.cancel()
        async with self.slot(-1):
            self.cache.clear()
            self.gpu_retry = 0
            await self._stop()

    async def _request(self, mode: str, pack: Pack, cfg: Settings, who: str, text: str | None) -> bytes:
        request = {"who": who, "text": text} if text is not None else {"who": who, "op": "warm"}
        if mode == "gpu":
            ref = pack.reference(who, cfg.references.get(who, ""))
            if not cfg.gpu_python or not cfg.gpu_model or not ref or not Path(cfg.gpu_model).is_dir():
                raise FileNotFoundError("GPU")
            args = (cfg.gpu_python, "gpu", cfg.gpu_model)
            if args != self.identity and cfg.profile == "balanced":
                free = await gpu_free_mb()
                if free is not None and free < 3072:
                    raise LowMemory()
            request.update(reference=base64.b64encode(await decode(ref.path)).decode(), transcript=ref.text)
        else:
            if not pack.root and not cfg.cpu_engine:
                raise EngineError("укажите папку voice_engine")
            root = Path(cfg.cpu_engine) if cfg.cpu_engine else pack.root / "voice_engine"
            python = cfg.cpu_python or str(root / "python/python.exe")
            if (
                not (root / "cpu_voice/bert.onnx").is_file()
                or not (root / f"cpu_voice/{who}.npz").is_file()
            ):
                raise EngineError("не найдены модели в voice_engine/cpu_voice")
            if not cfg.allow_cpu:
                raise PermissionError()
            args = (python, "cpu", str(root))
        python = Path(args[0])
        if not python.is_absolute() or not python.is_file():
            raise EngineError("не найден Python для синтеза")
        if self.idle:
            self.idle.cancel()
        if args != self.identity or not self.process or self.process.returncode is not None:
            await self._stop()
            self.process = await asyncio.create_subprocess_exec(
                str(python),
                "-I",
                "-B",
                "-u",
                str(WORKER),
                *args[1:],
                str(CORE),
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.DEVNULL,
                limit=16 * 1024 * 1024,
                **HIDDEN,
            )
            self.identity = args
        self.process.stdin.write((json.dumps(request) + "\n").encode())
        await self.process.stdin.drain()
        while data := await self.process.stdout.readline():
            if not data.startswith(b"{"):
                continue
            result = json.loads(data)
            if "error" in result:
                error = str(result["error"])
                if not re.fullmatch(r"[a-zA-Z0-9_]{1,60}", error):
                    error = "ошибка синтеза"
                raise EngineError(error)
            if mode != "cpu" or not self.resident(cfg):
                self.idle = asyncio.get_running_loop().call_later(
                    600, lambda: asyncio.create_task(self.close())
                )
            if text is None:
                if result.get("ready") != who:
                    raise EngineError("unexpected warmup response")
                return b""
            return base64.b64decode(result["wav"])
        raise EngineError(f"движок завершился с кодом {await self.process.wait()}")

    def timeout(self, mode: str, who: str, preview: bool) -> int:
        # The CPU worker imports its libraries and lazily loads each speaker's ONNX models.
        if mode == "cpu" and (
            who not in self.loaded_voices
            or not self.process
            or self.process.returncode is not None
            or not self.identity
            or self.identity[1] != mode
        ):
            return CPU_START_TIMEOUT
        return 90 if preview else SPEECH_TIMEOUT

    @staticmethod
    def resident(cfg: Settings) -> bool:
        return cfg.profile == "quality" and cfg.voice == "cpu" and cfg.allow_cpu

    async def exchange(
        self, mode: str, pack: Pack, cfg: Settings, who: str, text: str | None, timeout: int
    ) -> bytes:
        async def read():
            try:
                data = await asyncio.wait_for(self._request(mode, pack, cfg, who, text), timeout)
                self.loaded_voices.add(who)
                return data
            except (Exception, asyncio.CancelledError):
                await self._stop()
                raise

        self.inflight = task = asyncio.create_task(read())
        try:
            return await asyncio.shield(task)
        except asyncio.CancelledError:
            # Discard this reply. Preserve a healthy worker on an ordinary interruption.
            # Explicit close cancels the IO task itself, including on application shutdown.
            await asyncio.gather(task, return_exceptions=True)
            raise
        finally:
            self.inflight = None

    async def warm(self, pack: Pack, cfg: Settings) -> None:
        if not self.resident(cfg):
            return
        for who in ("neuro", "evil"):
            async with self.slot(3):
                if self.timeout("cpu", who, False) == CPU_START_TIMEOUT:
                    await self.exchange("cpu", pack, cfg, who, None, CPU_START_TIMEOUT)

    async def render(self, line: Line, pack: Pack, cfg: Settings, preview=False, private=False) -> Audio:
        if cfg.voice == "off":
            return Audio()
        if not line.en:
            return Audio(source="Только текст · модель не вернула английскую фразу")
        text = re.sub(r"\([^)]*\)|\*[^*]*\*", " ", line.en).strip()
        who = line.who
        key = (who, text, cfg.voice, str(pack.root), cfg.references.get(who))
        queued = time.monotonic()
        clip = pack.clips[who].get(line.en) or pack.clips[who].get(text)
        if not preview and clip:
            try:
                result = await recording(clip.path)
                return replace(result, render_ms=round((time.monotonic() - queued) * 1000))
            except OSError:
                pass
        if not preview and not private and key in self.cache:
            return replace(self.cache[key], queue_ms=0, render_ms=0)
        priority = {"scene_audio": 1, "scene_variant": 2, "self_check": 3}.get(
            asyncio.current_task().get_name(), 0
        )
        async with self.slot(priority):
            started = time.monotonic()
            failed = []
            for mode in ["gpu", "cpu"] if cfg.voice == "gpu" else ["cpu"]:
                if mode == "gpu" and not preview and time.monotonic() < self.gpu_retry:
                    failed.append("GPU")
                    continue
                timeout = self.timeout(mode, who, preview)
                try:
                    data = await self.exchange(mode, pack, cfg, who, text, timeout)
                    output = audio(data, ("GPU → " if failed else "") + mode.upper())
                    output = replace(
                        output,
                        queue_ms=round((started - queued) * 1000),
                        render_ms=round((time.monotonic() - started) * 1000),
                    )
                    if not private and not failed and not preview:
                        self.cache[key] = output
                        if len(self.cache) > 16:
                            self.cache.popitem(last=False)
                    return output
                except Exception as ex:
                    details = {
                        FileNotFoundError: "нет файлов",
                        PermissionError: "нужно разрешение",
                        LowMemory: "мало видеопамяти",
                        TimeoutError: f"нет ответа за {timeout} с",
                        EngineError: str(ex),
                    }
                    failed.append(mode.upper() + " " + details.get(type(ex), type(ex).__name__))
                    if mode == "gpu":
                        self.gpu_retry = time.monotonic() + 60
            return Audio(source="Текст · " + ", ".join(failed))
