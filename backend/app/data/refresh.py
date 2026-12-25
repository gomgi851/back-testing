"""Answer from the cache at once and renew it behind the scenes.

Every source is cached with a time to live. Past that age the old copy is still served (up to a
limit set by the caller) while ``background`` fetches a new one, so a page never waits for a
source it has seen before. ``start`` also renews what was looked at recently before anyone asks.
"""

from __future__ import annotations

import json
import logging
import threading
import time
from collections.abc import Callable

from .. import db

log = logging.getLogger(__name__)

RETRY_AFTER = 600  # seconds before a failed refresh is tried again; grows sixfold per failure
RETRY_MAX = 6 * 3600
KEEP_DAYS = 14  # renew symbols looked at within this many days
CYCLE = 600  # seconds between two rounds

_guard = threading.Lock()
_running: set[str] = set()
_failed: dict[str, tuple[float, int]] = {}  # key -> (last failure, failures in a row)
_slots = threading.Semaphore(3)  # refreshes at a time
_used: dict[str, float] = {}  # "kind:symbol" -> last look, not saved yet
_stop = threading.Event()


def failing(key: str) -> bool:
    """Whether the last refresh failed and it is too early to try again."""
    at, times = _failed.get(key, (0.0, 0))
    return times > 0 and time.time() - at < min(RETRY_AFTER * 6 ** (times - 1), RETRY_MAX)


def running(key: str) -> bool:
    return key in _running


def report(key: str, ok: bool) -> None:
    """Record the outcome of a refresh, however it was started."""
    with _guard:
        if ok:
            _failed.pop(key, None)
        else:
            _failed[key] = (time.time(), _failed.get(key, (0, 0))[1] + 1)


def _claim(key: str) -> bool:
    with _guard:
        if key in _running or failing(key) or _stop.is_set():
            return False
        _running.add(key)
        return True


def _run(key: str, fetch: Callable[[], object]) -> None:
    try:
        with _slots:
            fetch()
        report(key, True)
    except Exception as e:  # noqa: BLE001 - the old copy stays in use
        log.warning("refresh of %s failed: %s", key, e)
        report(key, False)
    finally:
        with _guard:
            _running.discard(key)


def background(key: str, fetch: Callable[[], object]) -> bool:
    """Run ``fetch`` in the background unless it is already running or has just failed."""
    if not _claim(key):
        return False
    try:
        threading.Thread(target=_run, args=(key, fetch), name=f"refresh-{key}", daemon=True).start()
    except RuntimeError:  # no more threads
        with _guard:
            _running.discard(key)
        return False
    return True


def touch(kind: str, symbol: str) -> None:
    """Remember that someone looked at this, so that it is kept fresh."""
    with _guard:
        _used[f"{kind}:{symbol}"] = time.time()


def recent() -> list[tuple[str, str]]:
    """(kind, symbol) looked at within ``KEEP_DAYS``, latest first; saved so that it survives a restart."""
    try:
        seen = json.loads(db.kv_get("used") or "{}")
    except ValueError:
        seen = {}
    with _guard:
        new = dict(_used)
    limit = time.time() - KEEP_DAYS * 86400
    merged = {k: t for k, t in (seen | new).items() if t > limit}
    if merged != seen:
        db.kv_set("used", json.dumps(merged))
    with _guard:  # forget what is saved now, but not a look that came in meanwhile
        for k, t in new.items():
            if _used.get(k) == t:
                del _used[k]
    return [tuple(k.split(":", 1)) for k in sorted(merged, key=merged.get, reverse=True)]


def _round(renew: Callable[[str, str], None], extra: Callable[[], None]) -> None:
    try:
        extra()
    except Exception as e:  # noqa: BLE001 - the stocks below have their own sources
        log.warning("shared refresh failed: %s", e)
    for kind, symbol in recent():
        key = f"{kind}:{symbol}"
        if _claim(key):
            _run(key, lambda: renew(kind, symbol))


def start(renew: Callable[[str, str], None], extra: Callable[[], None]) -> None:
    """Every ``CYCLE`` seconds: ``extra()``, then ``renew(kind, symbol)`` for each recent look."""
    _stop.clear()

    def loop() -> None:
        while True:
            try:
                _round(renew, extra)
            except Exception as e:  # noqa: BLE001 - a locked database must not end the rounds
                log.warning("refresh round failed: %s", e)
            if _stop.wait(CYCLE):
                return

    threading.Thread(target=loop, name="refresh", daemon=True).start()


def stop() -> None:
    """End the rounds and save the latest looks."""
    _stop.set()
    recent()
