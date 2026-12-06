"""Watch the focused session after a relay and announce the outcome.

Polls the session list `GET /api/chat/slots` (the gateway client's `get_slot`, which reads one row from the list)
every ~2.5 s, backing off to 6 s while nothing changes, and stops as soon as the session is idle with an empty queue,
the voice session stops, the cap is hit or the reads keep failing. It announces three things and nothing else:

* ``done``      the turn finished (a clipped, fenced slice of the latest assistant message rides along)
* ``approval``  a tool approval is waiting. ANNOUNCE ONLY: nothing here (or anywhere in this app) answers it
* ``error``     the session reported an error, or the reads failed repeatedly

Evidence for the signals (installed 0.15.0rc2): slot detail carries `running`, `queue`, `total` and `messages`
(`dashboard/chat_api/slot_detail.py:1436-1470`); an unresolved approval is a message with role `permission` and
falsy `meta.resolved` (main bundle). An app's POST /api/chat while the turn runs is QUEUED, never a steer
(`chat_send.py:1109-1124,1276`), so a second relay simply joins the queue and this watcher keeps going until the
queue drains.
"""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass
from typing import Any, Awaitable, Callable

from .gateway import GatewayError, GatewayPort

POLL_FIRST = 2.5
POLL_MAX = 6.0
MAX_SECONDS = 15 * 60
NEVER_STARTED_SECONDS = 45.0
MAX_FAILS = 3


@dataclass
class Announcement:
    kind: str            # done | approval | error
    title: str = ""
    text: str = ""       # latest assistant text (raw; the caller clips and fences it)


Announce = Callable[[Announcement], Awaitable[None]]


class RelayWatcher:
    def __init__(self, gateway: GatewayPort, *, announce: Announce,
                 sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
                 clock: Callable[[], float] = time.monotonic) -> None:
        self._gw = gateway
        self._announce = announce
        self._sleep = sleep
        self._clock = clock
        self._task: asyncio.Task[None] | None = None
        self.polls = 0
        self.key = ""
        self._baseline: int | None = None
        self._saw_running = False
        self._approval_announced = False
        self._relays = 0

    @property
    def active(self) -> bool:
        return self._task is not None and not self._task.done()

    def note_relay(self, key: str, baseline_total: int | None) -> None:
        """A prompt was sent (or queued). Start watching, or keep watching if already doing so."""
        self._relays += 1
        if self.active and key == self.key:
            return
        self.stop()
        self.key, self._baseline, self._saw_running = key, baseline_total, False
        self._approval_announced = False
        self._task = asyncio.create_task(self._run())

    def stop(self) -> None:
        task, self._task = self._task, None
        if task is not None and not task.done() and task is not asyncio.current_task():
            task.cancel()

    async def _run(self) -> None:
        started = self._clock()
        delay = POLL_FIRST
        fails = 0
        last_sig: Any = None
        while True:
            await self._sleep(delay)
            now = self._clock()
            if now - started > MAX_SECONDS:
                return
            self.polls += 1
            try:
                d = await self._gw.get_slot(self.key, 6)
                fails = 0
            except GatewayError:
                fails += 1
                if fails >= MAX_FAILS:
                    await self._announce(Announcement("error", text="Reading the session failed repeatedly."))
                    return
                continue
            if d.get("running"):
                self._saw_running = True
            if d.get("last_error"):
                await self._announce(Announcement("error", d.get("title", ""), d["last_error"]))
                return
            if d.get("pending_approval") and not self._approval_announced:
                self._approval_announced = True
                await self._announce(Announcement("approval", d.get("title", "")))
            elif not d.get("pending_approval"):
                self._approval_announced = False  # a later approval is a new event
            idle = not d.get("running") and not d.get("queue_len") and not d.get("pending_approval")
            total = d.get("total")
            progressed = self._saw_running or (
                isinstance(total, int) and self._baseline is not None and total >= self._baseline + 2)
            if idle and progressed:
                await self._announce(Announcement("done", d.get("title", ""), d.get("last_assistant", "")))
                return
            if idle and not progressed and now - started > NEVER_STARTED_SECONDS:
                return  # the session never picked the prompt up; nothing true to announce
            sig = (d.get("running"), total, d.get("queue_len"), d.get("pending_approval"))
            delay = POLL_FIRST if sig != last_sig else min(POLL_MAX, delay * 1.5)
            last_sig = sig
