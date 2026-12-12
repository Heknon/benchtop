"""Live content reload (BENCHTOP_RELOAD) that never holds up a request.

Reading every lesson can be slow: a bind mount from a Windows or macOS host into
a container's VM takes seconds to walk. So a request only *pokes* the reloader.
The reload runs in a background thread, at most once per ``every`` seconds, and
the request waits for it only ``wait`` seconds. Where files are quick to read,
the reload finishes inside that wait and an author sees the edit at once.
Where they are slow, the request serves the content already loaded, and the
edit shows on a later request.
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable

import yaml

log = logging.getLogger("benchtop.reloading")

# PyYAML's C parser when it is built in, several times faster than the pure-Python one.
_SafeLoader = getattr(yaml, "CSafeLoader", yaml.SafeLoader)


def load_yaml(text: str):
    """``yaml.safe_load``, with the C parser when it is available."""
    return yaml.load(text, Loader=_SafeLoader)  # noqa: S506 - a safe loader


class Reloader:
    def __init__(self, fn: Callable[[], None], name: str, every: float = 2.0, wait: float = 0.25):
        self.fn, self.name, self.every, self.wait = fn, name, every, wait
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self._last = float("-inf")
        self._warned = False

    def poke(self) -> None:
        with self._lock:
            if (self._thread and self._thread.is_alive()) or time.monotonic() - self._last < self.every:
                return
            self._last = time.monotonic()
            self._thread = t = threading.Thread(target=self._run, name=f"reload-{self.name}", daemon=True)
            t.start()
        t.join(self.wait)

    def _run(self) -> None:
        started = time.monotonic()
        try:
            self.fn()
        except Exception:  # a broken edit must not take the site down; the last good content stays
            log.exception("reload of %s failed", self.name)
        took = time.monotonic() - started
        if took > 1 and not self._warned:
            self._warned = True
            log.info("reload of %s took %.1fs: slow file access? Set BENCHTOP_RELOAD=false if you are not editing lessons", self.name, took)
