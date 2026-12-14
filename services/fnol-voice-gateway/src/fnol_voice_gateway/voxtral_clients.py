"""Path A realtime sockets and Path B audio-direct chat. Transports are injected."""

from __future__ import annotations

import asyncio
import re
from dataclasses import dataclass
from typing import Any

PATH_A_STT = "voxtral-mini-transcribe-realtime-3-0"
PATH_A_TTS = "voxtral-mini-tts-3-0"
PATH_A_SLOTS = "mistral-small-2603"
PATH_B_AUDIO = "mistralai/Voxtral-Small-24B-2507"
PATH_B_TTS = "mistralai/Voxtral-4B-TTS-2603"

_EMOJI = re.compile(
    "["
    "\U0001F300-\U0001FAFF"
    "\U00002600-\U000027BF"
    "\U0001F1E6-\U0001F1FF"
    "]",
    flags=re.UNICODE,
)
_BRACKET = re.compile(r"\[(?:pace|emotion)=[^\]]*\]")


@dataclass(frozen=True)
class VoxtralConfig:
    path: str = "A"
    stt_model: str = PATH_A_STT
    tts_model: str = PATH_A_TTS
    slot_model: str = PATH_A_SLOTS

    @classmethod
    def path_b(cls) -> "VoxtralConfig":
        return cls(path="B", stt_model=PATH_B_AUDIO, tts_model=PATH_B_TTS, slot_model=PATH_B_AUDIO)


class VoxtralRealtimeSTT:
    def __init__(self, config: VoxtralConfig | None = None) -> None:
        self.config = config or VoxtralConfig()

    def session_update(self, directive: dict[str, Any]) -> dict[str, Any]:
        bias = [str(item) for item in (directive.get("context_bias") or []) if str(item).strip()]
        turn = {"type": "server_vad"}
        return {
            "type": "session.update",
            "model": self.config.stt_model,
            "session": {
                "input_audio_format": {"type": "pcm_s16le", "rate": 16000},
                "target_streaming_delay_ms": directive.get("target_streaming_delay_ms", 240),
                "context_bias": bias[:100],
                "turn_detection": turn,
            },
        }

    def consume_events(self, events: list[dict[str, Any]]) -> str:
        parts: list[str] = []
        for event in events:
            if event.get("type") == "transcription.text.delta":
                parts.append(str(event.get("delta") or event.get("text") or ""))
        return "".join(parts)

    def should_barge(self, committed_text: str) -> bool:
        return len(committed_text.strip()) >= 3


class VoxtralTTSClient:
    def __init__(self, config: VoxtralConfig | None = None) -> None:
        self.config = config or VoxtralConfig()

    def strip_spoken(self, text: str) -> str:
        cleaned = _EMOJI.sub("", text or "")
        if self.config.path == "B":
            cleaned = _BRACKET.sub("", cleaned)
        return re.sub(r" {2,}", " ", cleaned).strip()

    def session_update(self, voice_id: str) -> dict[str, Any]:
        return {
            "type": "session.update",
            "model": self.config.tts_model,
            "session": {
                "voice": voice_id,
                "output_audio_format": {"type": "pcm_s16le", "rate": 24000},
            },
        }

    def speech_body(self, text: str, voice_id: str) -> dict[str, Any]:
        return {
            "model": PATH_B_TTS,
            "voice": voice_id,
            "input": self.strip_spoken(text),
        }

    async def speak(self, text: str, cancel_event: asyncio.Event, send_audio) -> None:
        spoken = self.strip_spoken(text)
        if cancel_event.is_set() or not spoken:
            return
        await send_audio(spoken.encode("utf-8"))
        if cancel_event.is_set():
            return


class VoxtralSlotExtractor:
    def __init__(self, config: VoxtralConfig | None = None) -> None:
        self.config = config or VoxtralConfig()

    def tool_schema(self) -> dict[str, Any]:
        return {
            "type": "function",
            "function": {
                "name": "submit_fnol_checkpoints",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "updates": {"type": "array"},
                        "needs_clarification": {"type": "boolean"},
                    },
                    "required": ["updates", "needs_clarification"],
                },
            },
        }

    def path_b_request(self, audio_b64: str) -> dict[str, Any]:
        return {
            "model": PATH_B_AUDIO,
            "temperature": 0.2,
            "top_p": 0.95,
            "messages": [
                {
                    "role": "user",
                    "content": [{"type": "input_audio", "input_audio": {"data": audio_b64}}],
                }
            ],
            "tools": [self.tool_schema()],
        }

    def parse_tool_call(self, payload: dict[str, Any]) -> dict[str, Any]:
        updates = payload.get("updates") or []
        return {
            "updates": list(updates),
            "needs_clarification": bool(payload.get("needs_clarification")),
        }
