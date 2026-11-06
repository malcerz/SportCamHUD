"""One bounded, deduplicated worker for interactive map viewport requests."""
from collections import OrderedDict
import threading
import time


class PreviewViewportPrefetch:
    def __init__(self, retry_delay=10.0):
        self._condition = threading.Condition()
        self._pending = OrderedDict()
        self._active = None
        self._recent = OrderedDict()
        self._thread = None
        self._revision = 0
        self._retry_delay = retry_delay
        self.threads_started = 0
        self._stopping = False

    @property
    def revision(self):
        with self._condition:
            return self._revision

    def cancel(self):
        """Clear queued viewport tasks without stopping the worker thread."""
        with self._condition:
            self._pending.clear()

    def stop(self, timeout: float = 0.5) -> bool:
        """Gracefully stop worker and clear queued tasks with bounded timeout."""
        with self._condition:
            self._stopping = True
            self._pending.clear()
            self._condition.notify_all()
        t = self._thread
        if t is not None and t.is_alive():
            t.join(timeout=timeout)
        return t is None or not t.is_alive()

    def schedule(self, key, task):
        with self._condition:
            if self._stopping:
                self._stopping = False
            if key == self._active or key in self._pending:
                return False
            if time.monotonic() - self._recent.get(key, float("-inf")) < self._retry_delay:
                return False
            self._pending[key] = task
            while len(self._pending) > 8:
                self._pending.popitem(last=False)
            if self._thread is None or not self._thread.is_alive():
                self._thread = threading.Thread(target=self._run, name="TeleM-PreviewTiles", daemon=True)
                self.threads_started += 1
                self._thread.start()
            self._condition.notify()
            return True

    def _run(self):
        while True:
            with self._condition:
                self._condition.wait_for(lambda: bool(self._pending) or self._stopping)
                if self._stopping:
                    break
                key, task = self._pending.popitem(last=True)
                self._active = key
            try:
                if not self._stopping:
                    task()
            except Exception:
                pass  # Preview retains its route and marker while offline.
            finally:
                with self._condition:
                    self._revision += 1
                    self._recent[key] = time.monotonic()
                    while len(self._recent) > 128:
                        self._recent.popitem(last=False)
                    self._active = None


preview_viewport_prefetch = PreviewViewportPrefetch()
