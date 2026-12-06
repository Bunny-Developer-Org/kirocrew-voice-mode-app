"""Relay mode: the owner's own words become the prompt, verbatim, from the provider's INPUT transcript.

The voice model never supplies prompt text. `relay_user_request(turn_id)` names a stored utterance; this module
holds those utterances and decides whether one is fit to send (length cap, noise filter). Turn ids are backend
counters, so a model-invented or injected id resolves to nothing.

shortcut: filler/noise detection is a small word list plus length rules; widen when live transcripts show misses.
"""

from __future__ import annotations

import asyncio
import re
import time
import unicodedata
from dataclasses import dataclass, field
from typing import Any, Callable

MAX_RELAY_CHARS = 2000
MIN_RELAY_CHARS = 4
SETTLE_QUIET_SECONDS = 0.6
SETTLE_TIMEOUT_SECONDS = 3.0
KEEP_TURNS = 20
RESTATE_MIN = 12
GAP_NEW_TURN_SECONDS = 2.5  # a pause this long between user chunks means a new utterance
_FILLERS = frozenset({
    "uh", "um", "umm", "uhh", "hmm", "mm", "mhm", "ah", "oh", "er", "erm", "eh", "yeah",
    "hey", "hello", "hi", "right", "so", "well", "like", "huh", "mhmm",
})
# A one-word answer to the agent's question is a real prompt ("yes", "no", "go ahead" is longer anyway).
_SHORT_OK = frozenset({"yes", "no", "ok", "okay", "yep", "nope", "go", "continue", "proceed", "tak", "nie"})
_BAD = frozenset({"Cc", "Cf", "Co", "Cs"})


def clean_transcript(text: str) -> str:
    """Drop control, bidi/zero-width, private-use and surrogate characters; keep everything else as spoken."""
    return "".join(c for c in text if c in "\n\t " or unicodedata.category(c) not in _BAD).strip()


def validate_relay_text(text: str) -> str | None:
    """None when the text may be relayed, else a short refusal code."""
    t = text.strip()
    if not t:
        return "empty"
    if len(t) > MAX_RELAY_CHARS:
        return "too_long"
    words = re.findall(r"[^\W_]+", t, flags=re.UNICODE)
    short_ok = len(words) == 1 and words[0].lower() in _SHORT_OK
    if len(t) < MIN_RELAY_CHARS and not short_ok:
        return "too_short"
    if len("".join(words)) < 3 and not short_ok:
        return "noise"
    if all(w.lower() in _FILLERS for w in words):
        return "noise"
    return None


@dataclass
class Turn:
    id: int
    text: str = ""
    sealed: bool = False      # assistant output started after this utterance: later user chunks open a new turn
    final: bool = False       # provider said the transcript is complete (Grok `completed`)
    relayed: bool = False
    last_chunk: float = 0.0
    item_id: str = ""         # provider item id (Grok); later events for the same item update THIS turn, never a new one


@dataclass
class Turns:
    """Verbatim user utterances of one voice session, newest last."""

    clock: Callable[[], float] = time.monotonic
    turns: list[Turn] = field(default_factory=list)
    _next: int = 1

    def on_user_text(self, text: str, *, cumulative: bool = False, final: bool = False, item_id: str = "") -> Turn:
        if item_id:
            known = next((t for t in reversed(self.turns) if t.item_id == item_id), None)
            if known is not None:
                # Same utterance again: a later `updated`, a correction, or a repeated `completed`. Update the text
                # only while nothing was sent and the final text is not yet in; never open a second turn for it.
                if not known.relayed and not (known.final and not final):
                    known.text = text
                    known.last_chunk = self.clock()
                    known.final = known.final or final
                return known
            cur = Turn(self._next, item_id=item_id)
            self._next += 1
            self.turns.append(cur)
            del self.turns[:-KEEP_TURNS]
            cur.text = text
            cur.last_chunk = self.clock()
            cur.final = final
            return cur
        cur = self.turns[-1] if self.turns else None
        gap = cur is not None and cur.last_chunk and self.clock() - cur.last_chunk > GAP_NEW_TURN_SECONDS
        fresh = cur is None or cur.sealed or cur.final or cur.relayed or gap
        if fresh:
            cur = Turn(self._next)
            self._next += 1
            self.turns.append(cur)
            del self.turns[:-KEEP_TURNS]
        if not cumulative and not fresh:
            # Gemini may re-send the whole utterance (seen in the owner's screenshot: the same sentence twice, the second
            # longer). A restatement replaces; a repeat of something already held is ignored; real chunks append.
            held, new = cur.text.strip(), text.strip()
            if len(held) >= RESTATE_MIN and new.startswith(held):
                cumulative = True
            elif len(new) >= RESTATE_MIN and new in held:
                return cur
        cur.text = text if cumulative else cur.text + text
        cur.last_chunk = self.clock()
        if final:
            cur.final = True
        return cur

    def seal(self) -> None:
        """Assistant output (audio, transcript, tool call) began: the open utterance is complete."""
        if self.turns:
            self.turns[-1].sealed = True

    def get(self, turn_id: Any) -> Turn | None:
        if turn_id is None:
            unrelayed = [t for t in self.turns if t.text.strip() and not t.relayed]
            return unrelayed[-1] if unrelayed else (self.turns[-1] if self.turns else None)
        if isinstance(turn_id, bool) or not isinstance(turn_id, int):
            return None
        return next((t for t in self.turns if t.id == turn_id), None)

    async def settled(self, turn: Turn, *, quiet: float = SETTLE_QUIET_SECONDS, timeout: float = SETTLE_TIMEOUT_SECONDS,
                      sleep: Callable[[float], Any] = asyncio.sleep) -> str:
        """Wait until the transcript of *turn* stops changing (Gemini sends no final flag, ordering vs tool calls is open)."""
        waited = 0.0
        step = 0.1
        while not turn.final and waited < timeout:
            if self.clock() - turn.last_chunk >= quiet and turn.text.strip():
                break
            await sleep(step)
            waited += step
        return clean_transcript(turn.text)
