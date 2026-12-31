"""Report transport health separately from answer validity. No request bodies are retained."""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING

import httpx

from .ai import LocalClients, Provider
from .state import endpoint

if TYPE_CHECKING:
    from .jobs import Jobs
    from .state import Settings

BACKOFF = (3, 10, 30, 60)
Key = tuple[str, str]


@dataclass
class Health:
    state: str = "Проверка"
    attempts: int = 0
    due: float = 0.0
    latency: float | None = None

    def fail(self, now: float, reason: str) -> None:
        self.state = reason
        self.due = now + BACKOFF[min(self.attempts, len(BACKOFF) - 1)]
        self.attempts += 1

    def ready(self, state: str = "Подключено") -> None:
        self.state = state
        self.attempts = 0
        self.due = 0.0


class Connections:
    def __init__(self, jobs: Jobs, changed: Callable[[], None]):
        self.jobs = jobs
        self.changed = changed
        self.pool = LocalClients()
        self.status: dict[Key, Health] = {}
        self.pending: set[str] = set()

    def configure(self, cfg: Settings, probe: bool = True) -> None:
        self.jobs.cancel(*("link:" + url for url in self.pending))
        self.pending.clear()
        self.status.clear()
        models = [(cfg.vision_url, cfg.vision_model)]
        if not cfg.cloud or cfg.memory:
            models.append((cfg.local_url, cfg.local_model))
        for url, model in models:
            if model.strip():
                self.status[endpoint(url), model.strip()] = Health()
        if probe:
            self.check(force=True)

    def provider(self, url: str, model: str, **kwargs) -> Provider:
        api = Provider(url, model, **kwargs)
        if not api.cloud:
            api.pool = self.pool
        return api

    def unavailable(self, url: str, model: str) -> bool:
        url = endpoint(url)
        h = self.status.get((url, model.strip()))
        return bool(h and h.attempts)

    def describe(self, url: str, model: str) -> str:
        if not model:
            return "Автономно"
        url = endpoint(url)
        h = self.status.get((url, model.strip()))
        if not h:
            return "Нет проверки"
        value = "Проверка" if url in self.pending else h.state
        if h.attempts and url not in self.pending:
            value += f" · повтор через {max(0, round(h.due - time.monotonic()))} с"
        if h.latency is not None:
            value += f" · {h.latency * 1000:.0f} мс"
        return value

    def report(self, api: Provider, error: Exception | None) -> None:
        if api.cloud or not api.model:
            return
        h = self.status.setdefault((api.base, api.model), Health())
        now = time.monotonic()
        if error is None:
            h.ready()
        elif isinstance(
            error, (httpx.NetworkError, httpx.ConnectTimeout, httpx.RemoteProtocolError, ConnectionError)
        ) or (isinstance(error, httpx.HTTPStatusError) and error.response.status_code in (502, 503, 504)):
            if api.base in self.pending:
                self.pending.remove(api.base)
                self.jobs.cancel("link:" + api.base)
            for (url, _), health in self.status.items():
                if url == api.base and not health.attempts:
                    health.fail(now, "Сервер недоступен")
        elif isinstance(error, httpx.HTTPStatusError) and error.response.status_code == 404:
            if not h.attempts:
                h.fail(now, "Модель недоступна")
        else:
            # Slow inference, a malformed answer or a voice error does not prove a disconnect.
            return
        self.changed()

    def check(self, force: bool = False) -> None:
        now = time.monotonic()
        for url in {u for (u, _), h in self.status.items() if force or (h.due and now >= h.due)}:
            if url not in self.pending:
                self.probe(url, now)

    def probe(self, url: str, started: float, finished: Callable[[], None] | None = None) -> None:
        url = endpoint(url)
        if url in self.pending:
            return
        self.pending.add(url)

        def received(models: list[str] | None, error: Exception | None):
            self.pending.discard(url)
            now = time.monotonic()
            for (address, model), h in self.status.items():
                if address != url:
                    continue
                h.latency = now - started
                if isinstance(error, httpx.HTTPStatusError) and error.response.status_code in (
                    404,
                    405,
                    501,
                ):
                    h.ready("Список моделей не поддерживается")
                elif error:
                    h.fail(now, "Сервер недоступен")
                elif model not in (models or []):
                    h.fail(now, "Модель недоступна")
                else:
                    h.ready()
            self.changed()
            if finished:
                finished()

        self.jobs.start("link:" + url, self.provider(url, "").models(), received)
