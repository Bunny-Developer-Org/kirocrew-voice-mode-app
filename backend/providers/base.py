"""Provider interface shared by the Gemini and Grok adapters.

An adapter owns one vendor WebSocket. It turns vendor messages into the small
event set below and the page's PCM into vendor frames. The socket is created by
a ``connector`` so tests inject a fake and no test touches the network.

Socket contract (matches ``websockets`` client connections):
    await sock.send(str | bytes)
    async for msg in sock            # str | bytes
    await sock.close()
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, AsyncIterator, Awaitable, Callable, Protocol


class Socket(Protocol):
    async def send(self, data: str | bytes) -> None: ...
    async def close(self) -> None: ...
    def __aiter__(self) -> AsyncIterator[str | bytes]: ...


# connector(url, headers) -> socket. Headers carry the API key; never log them.
Connector = Callable[[str, dict[str, str]], Awaitable[Socket]]


async def websockets_connector(url: str, headers: dict[str, str]) -> Socket:
    import websockets  # imported late: tests never need it

    return await websockets.connect(  # type: ignore[no-any-return]
        url, additional_headers=headers, max_size=8 * 1024 * 1024, open_timeout=15
    )


@dataclass
class AudioOut:
    pcm: bytes  # PCM16 LE mono, 24 kHz


@dataclass
class Transcript:
    role: str  # "user" | "assistant"
    text: str
    final: bool = False
    cumulative: bool = False  # True: text replaces the open line (Grok "updated"); False: append
    item_id: str = ""  # provider conversation item (Grok `item_id`): every event of one utterance carries the same id


@dataclass
class Interrupted:
    pass


@dataclass
class TurnComplete:
    pass


@dataclass
class ToolCall:
    call_id: str
    name: str
    args: dict[str, Any] = field(default_factory=dict)


@dataclass
class ToolCancel:
    call_ids: list[str]


@dataclass
class GoAway:
    time_left: str = ""


@dataclass
class Resumable:
    handle: str


@dataclass
class ProviderError:
    message: str


@dataclass
class Closed:
    pass


@dataclass
class Usage:
    """A vendor usage report, raw (Gemini `usageMetadata`, Grok `response.done.response.usage`). Numbers only."""

    raw: dict


def model_usage_key(provider: str, model: str) -> str:
    """`provider/model` key for usage.json and the price table (`models/gemini-4-live` -> `gemini/gemini-4-live`)."""
    return f"{provider}/{model.split('/')[-1]}"


Event = (
    AudioOut | Transcript | Interrupted | TurnComplete | ToolCall | ToolCancel
    | GoAway | Resumable | ProviderError | Closed | Usage
)


class Provider:
    """Adapter interface. ``input_rate``/``output_rate`` are the page formats."""

    name = "base"
    input_rate = 16000
    output_rate = 24000

    async def connect(self) -> None:
        raise NotImplementedError

    async def send_audio(self, pcm: bytes) -> None:
        raise NotImplementedError

    async def send_tool_result(
        self, call_id: str, name: str, result: dict[str, Any], *, scheduling: str | None = None
    ) -> None:
        raise NotImplementedError

    async def update_language(self, bcp47: str) -> str:
        """Returns the method used: context_update | reconnect | hint."""
        raise NotImplementedError

    async def send_event(self, text: str) -> None:
        """Tell the model something happened (a session event) so it can say a short summary aloud."""
        raise NotImplementedError

    async def playback_idle(self) -> None:
        """Page reports its playback buffer drained (Grok sends response.create here)."""

    async def reconnect(self) -> None:
        """Re-open after GoAway using the stored resume handle."""
        raise NotImplementedError

    def events(self) -> AsyncIterator[Event]:
        raise NotImplementedError

    async def close(self) -> None:
        raise NotImplementedError


def safe_json(raw: str | bytes) -> dict[str, Any] | None:
    import json

    try:
        data = json.loads(raw)
    except (ValueError, TypeError):
        return None
    return data if isinstance(data, dict) else None
