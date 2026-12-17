"""Speech and slot extraction on Cloudera AI Inference.

STT is the NVIDIA Parakeet 1.1B CTC English offline NIM:
``POST {stt}/audio/transcriptions``.
TTS is the NVIDIA Magpie TTS Multilingual NIM:
``POST {tts}/audio/synthesize``.
Slots are an OpenAI-compatible chat completion on ``{llm}/chat/completions``.
Each base URL is the Cloudera endpoint through ``/v1``.
"""

from __future__ import annotations

import array
import asyncio
import json
import os
import re
import struct
import sys
import urllib.error
import urllib.request
from typing import Any, Awaitable, Callable, Optional

MAGPIE_TTS_MULTILINGUAL = "magpie-tts-multilingual"
MAGPIE_VOICE = "Magpie-Multilingual.EN-US.Aria.Neutral"
MAGPIE_LANGUAGE = "en-US"
MAGPIE_SAMPLE_RATE_HZ = 22050
MAGPIE_PCM_SAMPLE_RATES = frozenset({8000, 16000, 22050, 44100, 48000})
PARAKEET_SAMPLE_RATE_HZ = 16000
EXTRACTOR_MODEL = "nvidia/nemotron-3-super-120b-a12b"
_GENERIC_EXTRACT = (
    "Extract the active checkpoint answer and any other listed checkpoints explicitly stated by the caller. "
    "Put verbatim supporting caller text in response_notes. "
    "Set needs_clarification=true if the active checkpoint was not answered."
)

FilePart = tuple[str, bytes, str]
Poster = Callable[[str, dict[str, str], dict[str, str], Optional[FilePart]], Awaitable[bytes]]
JsonPoster = Callable[[str, dict[str, str], dict[str, Any]], Awaitable[bytes]]

_EMOJI = re.compile(
    "["
    "\U0001F300-\U0001FAFF"
    "\U00002600-\U000027BF"
    "\U0001F1E6-\U0001F1FF"
    "]",
    flags=re.UNICODE,
)
_BRACKET = re.compile(r"\[(?:pace|emotion)=[^\]]*\]")
_SPEAK_OPEN = "<speak>"
_SPEAK_CLOSE = "</speak>"


def magpie_voice(voice_id: str | None) -> str:
    """Playbook voice ids such as us_sarah_neutral use Aria Neutral."""
    text = (voice_id or "").strip()
    if text.startswith("Magpie-Multilingual."):
        return text
    return MAGPIE_VOICE


def pcm_rms(frame: bytes) -> float:
    """RMS of 16-bit signed little-endian PCM. No audioop."""
    count = len(frame) // 2
    if count == 0:
        return 0.0
    samples = array.array("h")
    samples.frombytes(frame[: count * 2])
    if sys.byteorder == "big":
        samples.byteswap()
    total = 0
    for sample in samples:
        total += sample * sample
    return (total / count) ** 0.5


def pcm_to_wav(pcm: bytes, sample_rate: int = PARAKEET_SAMPLE_RATE_HZ) -> bytes:
    """16-bit mono WAV. Parakeet accepts WAV, not raw PCM."""
    header = struct.pack(
        "<4sI4s4sIHHIIHH4sI",
        b"RIFF",
        36 + len(pcm),
        b"WAVE",
        b"fmt ",
        16,
        1,
        1,
        sample_rate,
        sample_rate * 2,
        2,
        16,
        b"data",
        len(pcm),
    )
    return header + pcm


def wav_to_pcm(payload: bytes) -> bytes:
    """Magpie LINEAR_PCM comes back as audio/wav. Playback wants the PCM frames."""
    if not payload.startswith(b"RIFF"):
        return payload
    marker = payload.find(b"data")
    if marker < 0 or marker + 8 > len(payload):
        return payload
    size = int.from_bytes(payload[marker + 4 : marker + 8], "little")
    start = marker + 8
    return payload[start : start + size]


def chunk_spoken(text: str, limit: int = 1800) -> list[str]:
    """Split on sentence boundaries outside tags. Keep each chunk within limit."""
    cleaned = (text or "").strip()
    if not cleaned:
        return []
    wrapped = cleaned.startswith(_SPEAK_OPEN) and cleaned.endswith(_SPEAK_CLOSE)
    body = cleaned[len(_SPEAK_OPEN) : -len(_SPEAK_CLOSE)].strip() if wrapped else cleaned
    budget = limit - len(_SPEAK_OPEN) - len(_SPEAK_CLOSE) if wrapped else limit
    if budget < 1:
        budget = limit
    parts = _pack_sentences(_sentences_outside_tags(body), budget)
    if wrapped:
        return [f"{_SPEAK_OPEN}{part}{_SPEAK_CLOSE}" for part in parts]
    return parts


def _sentences_outside_tags(text: str) -> list[str]:
    parts: list[str] = []
    buf: list[str] = []
    depth = 0
    index = 0
    while index < len(text):
        char = text[index]
        if char == "<":
            depth += 1
            buf.append(char)
        elif char == ">":
            depth = max(0, depth - 1)
            buf.append(char)
        elif depth == 0 and char in ".!?" and index + 1 < len(text) and text[index + 1].isspace():
            buf.append(char)
            parts.append("".join(buf).strip())
            buf = []
            while index + 1 < len(text) and text[index + 1].isspace():
                index += 1
        else:
            buf.append(char)
        index += 1
    tail = "".join(buf).strip()
    if tail:
        parts.append(tail)
    return [part for part in parts if part]


def _pack_sentences(sentences: list[str], limit: int) -> list[str]:
    chunks: list[str] = []
    current = ""
    for sentence in sentences:
        if len(sentence) > limit:
            if current:
                chunks.append(current)
                current = ""
            for start in range(0, len(sentence), limit):
                chunks.append(sentence[start : start + limit])
            continue
        candidate = sentence if not current else f"{current} {sentence}"
        if len(candidate) <= limit:
            current = candidate
        else:
            chunks.append(current)
            current = sentence
    if current:
        chunks.append(current)
    return chunks or [""]


async def read_utterance(
    queue: asyncio.Queue,
    *,
    threshold: float = 350,
    end_silence_ms: int = 750,
    sample_rate: int = PARAKEET_SAMPLE_RATE_HZ,
) -> bytes:
    """Capture 16 kHz PCM from the first voiced frame through trailing silence."""
    captured = bytearray()
    heard = False
    silence_ms = 0
    while True:
        frame = await queue.get()
        if frame is None:
            break
        if not frame:
            continue
        rms = pcm_rms(frame)
        duration = max(1, int((len(frame) // 2) * 1000 / sample_rate))
        if rms >= threshold:
            heard = True
            silence_ms = 0
            captured.extend(frame)
            continue
        if not heard:
            continue
        captured.extend(frame)
        silence_ms += duration
        if silence_ms >= end_silence_ms:
            break
    return bytes(captured)


def _token() -> str:
    return (os.getenv("KNOX_JWT") or os.getenv("CDP_TOKEN") or "").strip()


def _multipart(fields: dict[str, str], file: FilePart | None) -> tuple[str, bytes]:
    boundary = "fnolvoiceboundary"
    chunks: list[bytes] = []
    for key, value in fields.items():
        chunks.append(
            f'--{boundary}\r\nContent-Disposition: form-data; name="{key}"\r\n\r\n{value}\r\n'.encode()
        )
    if file is not None:
        filename, data, content_type = file
        chunks.append(
            (
                f'--{boundary}\r\nContent-Disposition: form-data; name="file"; '
                f'filename="{filename}"\r\nContent-Type: {content_type}\r\n\r\n'
            ).encode()
            + data
            + b"\r\n"
        )
    chunks.append(f"--{boundary}--\r\n".encode())
    return boundary, b"".join(chunks)


def _auth_headers(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"} if token else {}


async def _post_form(
    url: str,
    headers: dict[str, str],
    fields: dict[str, str],
    file: FilePart | None,
) -> bytes:
    boundary, body = _multipart(fields, file)
    return await _urlopen(url, body, {**headers, "Content-Type": f"multipart/form-data; boundary={boundary}"})


async def _post_json(url: str, headers: dict[str, str], body: dict[str, Any]) -> bytes:
    payload = json.dumps(body).encode("utf-8")
    return await _urlopen(url, payload, {**headers, "Content-Type": "application/json"})


async def _urlopen(url: str, body: bytes, headers: dict[str, str]) -> bytes:
    def send() -> bytes:
        request = urllib.request.Request(url, data=body, method="POST")
        for key, value in headers.items():
            if value:
                request.add_header(key, value)
        try:
            with urllib.request.urlopen(request) as response:
                return response.read()
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")
            raise RuntimeError(f"Cloudera AI Inference {exc.code} from {url}: {detail}") from exc

    return await asyncio.to_thread(send)


class ParakeetSTT:
    """Offline Parakeet 1.1B transcription on a Cloudera AI Inference endpoint."""

    def __init__(
        self,
        base_url: str | None = None,
        *,
        token: str | None = None,
        post: Poster | None = None,
    ) -> None:
        self.base_url = (base_url if base_url is not None else os.getenv("CAII_STT_BASE_URL", "")).rstrip("/")
        self.token = token if token is not None else _token()
        self._post = post or _post_form

    def transcription_request(self, pcm: bytes, language: str = "en-US") -> dict[str, Any]:
        return {
            "url": f"{self.base_url}/audio/transcriptions",
            "fields": {"language": language},
            "file": ("caller.wav", pcm_to_wav(pcm, PARAKEET_SAMPLE_RATE_HZ), "audio/wav"),
        }

    async def transcribe(self, pcm: bytes, language: str = "en-US") -> str:
        request = self.transcription_request(pcm, language)
        if not self.base_url:
            raise RuntimeError("CAII_STT_BASE_URL is required for Parakeet 1.1B")
        body = await self._post(request["url"], _auth_headers(self.token), request["fields"], request["file"])
        if not body:
            return ""
        text = body.decode("utf-8", errors="replace").strip()
        if text.startswith("{"):
            payload = json.loads(text)
            return str(payload.get("text") or "")
        return text

    def should_barge(self, committed_text: str) -> bool:
        return len(committed_text.strip()) >= 3


class MagpieTTSClient:
    """Magpie TTS Multilingual synthesis on a Cloudera AI Inference endpoint."""

    def __init__(
        self,
        base_url: str | None = None,
        *,
        token: str | None = None,
        voice_id: str = MAGPIE_VOICE,
        post: Poster | None = None,
    ) -> None:
        self.base_url = (base_url if base_url is not None else os.getenv("CAII_TTS_BASE_URL", "")).rstrip("/")
        self.token = token if token is not None else _token()
        self.voice_id = voice_id
        self._post = post or _post_form

    def strip_spoken(self, text: str) -> str:
        cleaned = _EMOJI.sub("", text or "")
        cleaned = _BRACKET.sub("", cleaned)
        return re.sub(r" {2,}", " ", cleaned).strip()

    def synthesize_request(
        self,
        text: str,
        voice_id: str | None = None,
        *,
        language_code: str | None = None,
        sample_rate_hz: int | None = None,
        voice_name: str | None = None,
    ) -> dict[str, Any]:
        rate = MAGPIE_SAMPLE_RATE_HZ if sample_rate_hz is None else sample_rate_hz
        if isinstance(rate, bool) or int(rate) not in MAGPIE_PCM_SAMPLE_RATES:
            raise ValueError(f"invalid sample_rate_hz: {rate}")
        return {
            "url": f"{self.base_url}/audio/synthesize",
            "model": MAGPIE_TTS_MULTILINGUAL,
            "fields": {
                "text": self.strip_spoken(text),
                "language": language_code or MAGPIE_LANGUAGE,
                "voice": magpie_voice(voice_name or voice_id or self.voice_id),
                "encoding": "LINEAR_PCM",
                "sample_rate_hz": str(int(rate)),
            },
        }

    async def speak(
        self,
        text: str,
        cancel_event: asyncio.Event,
        send_audio,
        voice_id: str | None = None,
        *,
        language_code: str | None = None,
        sample_rate_hz: int | None = None,
        voice_name: str | None = None,
        clear=None,
    ) -> None:
        spoken = self.strip_spoken(text)
        if not spoken:
            return
        if not self.base_url:
            raise RuntimeError("CAII_TTS_BASE_URL is required for Magpie TTS Multilingual")
        rate = MAGPIE_SAMPLE_RATE_HZ if sample_rate_hz is None else int(sample_rate_hz)
        frame_bytes = max(2, (rate // 10) * 2)
        for chunk in chunk_spoken(spoken):
            if cancel_event.is_set():
                if clear is not None:
                    await clear()
                return
            request = self.synthesize_request(
                chunk,
                voice_id,
                language_code=language_code,
                sample_rate_hz=rate,
                voice_name=voice_name,
            )
            audio = await self._post(request["url"], _auth_headers(self.token), request["fields"], None)
            if cancel_event.is_set() or not audio:
                if cancel_event.is_set() and clear is not None:
                    await clear()
                return
            pcm = wav_to_pcm(audio)
            for start in range(0, len(pcm), frame_bytes):
                if cancel_event.is_set():
                    if clear is not None:
                        await clear()
                    return
                piece = pcm[start : start + frame_bytes]
                if len(piece) % 2:
                    piece = piece[:-1]
                if piece:
                    await send_audio(piece)


def _checkpoint_specs(route: dict[str, Any]) -> list[dict[str, Any]]:
    voice = route.get("voice") or {}
    specs = voice.get("collectible_checkpoints") if isinstance(voice, dict) else None
    if specs:
        return list(specs)
    return [
        {
            "checkpoint_key": route.get("checkpoint_key"),
            "allowed_values": route.get("allowed_values"),
            "checkpoint_prompt": route.get("checkpoint_prompt") or "",
        }
    ]


def _slot_lines(specs: list[dict[str, Any]]) -> str:
    lines = []
    for spec in specs:
        parts = [str(spec.get("checkpoint_key") or "")]
        prompt = spec.get("checkpoint_prompt") or ""
        if prompt:
            parts.append(str(prompt))
        allowed = spec.get("allowed_values")
        if allowed:
            parts.append("allowed: " + ", ".join(str(item) for item in allowed))
        hint = spec.get("extractor_hint")
        if hint:
            parts.append(str(hint))
        lines.append(" - ".join(part for part in parts if part))
    return "\n".join(lines)


class CaiiSlotExtractor:
    """OpenAI-compatible checkpoint extraction on a Cloudera AI Inference endpoint."""

    def __init__(
        self,
        base_url: str | None = None,
        *,
        token: str | None = None,
        model: str | None = None,
        post: JsonPoster | None = None,
    ) -> None:
        self.base_url = (base_url if base_url is not None else os.getenv("CAII_LLM_BASE_URL", "")).rstrip("/")
        self.token = token if token is not None else _token()
        self.model = model if model is not None else os.getenv("CAII_EXTRACTOR_MODEL", EXTRACTOR_MODEL)
        self._post = post or _post_json

    def tool_schema(self, route: dict[str, Any]) -> dict[str, Any]:
        specs = _checkpoint_specs(route)
        keys = [spec.get("checkpoint_key") for spec in specs]
        return {
            "type": "function",
            "function": {
                "name": "submit_checkpoints",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "updates": {
                            "type": "array",
                            "items": {
                                "type": "object",
                                "properties": {
                                    "checkpoint_key": {"type": "string", "enum": keys},
                                    "response_value": {"type": "string"},
                                    "response_notes": {"type": "string"},
                                },
                                "required": ["checkpoint_key", "response_value"],
                            },
                        },
                        "needs_clarification": {"type": "boolean"},
                    },
                    "required": ["updates", "needs_clarification"],
                },
            },
        }

    def completion_request(self, transcript: str, route: dict[str, Any]) -> dict[str, Any]:
        voice = route.get("voice") if isinstance(route.get("voice"), dict) else {}
        instructions = str((voice or {}).get("extractor_instructions") or _GENERIC_EXTRACT)
        specs = _checkpoint_specs(route)
        system = instructions if not specs else f"{instructions}\n{_slot_lines(specs)}"
        return {
            "url": f"{self.base_url}/chat/completions",
            "body": {
                "model": self.model,
                "temperature": 0.0,
                "messages": [
                    {"role": "system", "content": system},
                    {"role": "user", "content": transcript},
                ],
                "tools": [self.tool_schema(route)],
                "tool_choice": {"type": "function", "function": {"name": "submit_checkpoints"}},
            },
        }

    async def extract_from_transcript(self, transcript: str, route: dict[str, Any]) -> dict[str, Any]:
        if not str(transcript or "").strip():
            return {"updates": [], "needs_clarification": True}
        if not self.base_url:
            raise RuntimeError("CAII_LLM_BASE_URL is required for checkpoint extraction")
        request = self.completion_request(transcript, route)
        body = await self._post(request["url"], _auth_headers(self.token), request["body"])
        if not body:
            return {"updates": [], "needs_clarification": True}
        payload = json.loads(body.decode("utf-8", errors="replace"))
        return self.parse_completion(payload)

    def parse_completion(self, payload: dict[str, Any]) -> dict[str, Any]:
        message = ((payload.get("choices") or [{}])[0].get("message") or {})
        calls = message.get("tool_calls") or []
        raw: Any = None
        if calls:
            raw = (calls[0].get("function") or {}).get("arguments")
        if raw in (None, ""):
            raw = message.get("content")
        if isinstance(raw, str):
            try:
                parsed = json.loads(raw)
            except json.JSONDecodeError:
                return {"updates": [], "needs_clarification": True}
        elif isinstance(raw, dict):
            parsed = raw
        else:
            return {"updates": [], "needs_clarification": True}
        if not isinstance(parsed, dict):
            return {"updates": [], "needs_clarification": True}
        return {
            "updates": list(parsed.get("updates") or []),
            "needs_clarification": bool(parsed.get("needs_clarification")),
        }


VoxtralSlotExtractor = CaiiSlotExtractor
