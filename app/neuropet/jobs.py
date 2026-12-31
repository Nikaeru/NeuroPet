"""Single asyncio thread with replaceable jobs and UI-thread completion."""

import asyncio
import threading
from collections.abc import Callable, Coroutine

from PySide6.QtCore import QObject, Signal, Slot


class Jobs(QObject):
    finished = Signal(str, int, object, object)
    preview = Signal(int, str)

    def __init__(self):
        super().__init__()
        self.loop = asyncio.new_event_loop()
        self.thread = threading.Thread(target=self.loop.run_forever, daemon=True, name="NeuroPet.IO")
        self.thread.start()
        self.serial = 0
        self.jobs = {}
        self.finished.connect(self._receive)

    def start(self, name: str, task: Coroutine, callback: Callable):
        self.cancel(name)
        self.serial += 1
        seq = self.serial

        async def run():
            asyncio.current_task().set_name(name)
            try:
                result = await task
            except asyncio.CancelledError:
                return
            except Exception as exc:
                self.finished.emit(name, seq, None, exc)
            else:
                self.finished.emit(name, seq, result, None)

        self.jobs[name] = (seq, asyncio.run_coroutine_threadsafe(run(), self.loop), callback)
        return seq

    @Slot(str, int, object, object)
    def _receive(self, name, seq, result, error):
        if self.current(name, seq):
            self.jobs.pop(name)[2](result, error)

    def current(self, name, seq):
        return name in self.jobs and self.jobs[name][0] == seq

    def cancel(self, *names):
        for name in names:
            if name in self.jobs:
                self.jobs.pop(name)[1].cancel()

    def close(self, cleanup: Coroutine):
        self.cancel(*list(self.jobs))

        async def finish():
            await cleanup
            pending = asyncio.all_tasks() - {asyncio.current_task()}
            for t in pending:
                t.cancel()
            await asyncio.gather(*pending, return_exceptions=True)
            await self.loop.shutdown_asyncgens()

        try:
            asyncio.run_coroutine_threadsafe(finish(), self.loop).result(6)
        finally:
            self.loop.call_soon_threadsafe(self.loop.stop)
            self.thread.join(3)
            if not self.thread.is_alive():
                self.loop.close()
