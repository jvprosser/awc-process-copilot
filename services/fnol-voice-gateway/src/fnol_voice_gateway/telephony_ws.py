"""Twilio media-stream framing. The socket send function is injected."""

from __future__ import annotations

import asyncio
import base64
from typing import Any, Awaitable, Callable

SendFn = Callable[[dict[str, Any]], Awaitable[None]]


class CallControlClient:
    def __init__(self, post: Callable[..., Awaitable[Any]] | None = None) -> None:
        self._post = post
        self.calls: list[dict[str, str]] = []

    async def post(self, call_sid: str, twiml: str, reason: str) -> None:
        self.calls.append({"call_sid": call_sid, "twiml": twiml, "reason": reason})
        if self._post is not None:
            await self._post(call_sid, twiml, reason)


class TwilioMediaStreamAdapter:
    def __init__(self, send: SendFn, call_control: CallControlClient | None = None) -> None:
        self._send = send
        self.call_control = call_control or CallControlClient()
        self._incoming: asyncio.Queue[bytes | None] = asyncio.Queue()
        self.stream_sid = ""
        self.outbound: list[dict[str, Any]] = []

    def incoming_pcm_16k(self) -> asyncio.Queue[bytes | None]:
        return self._incoming

    async def handle(self, event: dict[str, Any]) -> None:
        kind = event.get("event")
        if kind == "start":
            self.stream_sid = str((event.get("start") or {}).get("streamSid") or "")
            return
        if kind == "media":
            self.stream_sid = str(event.get("streamSid") or self.stream_sid)
            payload = str((event.get("media") or {}).get("payload") or "")
            await self._incoming.put(base64.b64decode(payload))
            return
        if kind == "stop":
            await self._incoming.put(None)

    async def play_pcm_24k(self, pcm: bytes) -> None:
        frame = {
            "event": "media",
            "streamSid": self.stream_sid,
            "media": {"payload": base64.b64encode(pcm).decode("ascii")},
        }
        self.outbound.append(frame)
        await self._send(frame)

    async def clear(self) -> None:
        frame = {"event": "clear", "streamSid": self.stream_sid}
        self.outbound.append(frame)
        await self._send(frame)

    async def clear_playback_buffer(self) -> None:
        await self.clear()

    async def transfer_to_emergency_or_adjuster(
        self, call_sid: str, target_e164: str, reason: str
    ) -> None:
        twiml = f"<Response><Dial>{target_e164}</Dial></Response>"
        await self.call_control.post(call_sid, twiml, reason)
