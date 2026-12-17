"""One phone call: draft, slot loop, finalize, then a single re-intake."""

from __future__ import annotations

import asyncio
from typing import Any, Awaitable, Callable, Optional

from fnol_voice_gateway.telephony_ws import TwilioMediaStreamAdapter
from fnol_voice_gateway.voxtral_clients import (
    MAGPIE_SAMPLE_RATE_HZ,
    MAGPIE_VOICE,
    CaiiSlotExtractor,
    MagpieTTSClient,
    ParakeetSTT,
    read_utterance,
)

ListenFn = Callable[[dict[str, Any]], Awaitable[dict[str, Any]]]
SpeakFn = Callable[[str], Awaitable[None]]


class CaiiFnolVoiceSession:
    def __init__(
        self,
        mcp: Any,
        media: TwilioMediaStreamAdapter,
        *,
        listen: Optional[ListenFn] = None,
        speak: SpeakFn | None = None,
        emergency_e164: str = "+18005550199",
        stt: ParakeetSTT | None = None,
        tts: MagpieTTSClient | None = None,
        extractor: CaiiSlotExtractor | None = None,
    ) -> None:
        self.mcp = mcp
        self.media = media
        self.listen = listen
        self.speak = speak or self._default_speak
        self.emergency_e164 = emergency_e164
        self.stt = stt or ParakeetSTT()
        self.tts = tts or MagpieTTSClient()
        self.extractor = extractor or CaiiSlotExtractor()
        self.spoken: list[str] = []
        self._voice_name = MAGPIE_VOICE
        self._language_code = "en-US"
        self._sample_rate_hz = MAGPIE_SAMPLE_RATE_HZ
        self._barge_in = True
        self._emergency_values: list[str] = []
        self._emergency_line = ""

    async def _default_speak(self, text: str) -> None:
        self.spoken.append(text)
        cancel = asyncio.Event()
        await self._say(text, cancel)

    async def start_and_run_call(
        self,
        policy_id: int,
        insurable_object_id: int,
        fnol_id: int | None = None,
        *,
        call_sid: str = "CA-test",
    ) -> dict[str, Any]:
        if fnol_id is None:
            draft = await self.mcp.write(
                "create_draft_fnol",
                {"policy_id": policy_id, "insurable_object_id": insurable_object_id},
            )
            if not draft.get("ok", True) and "fnol_id" not in draft:
                return draft
            fnol_id = int(draft["fnol_id"])
        route = await self.mcp.intake(fnol_id)
        while route.get("checkpoint_key") and not route.get("coworker"):
            self._apply_voice(route)
            heard = await self._speak_and_listen(route)
            updates = list(heard.get("updates") or [])
            if heard.get("needs_clarification") or not updates:
                vox = self._directive(route)
                await self.speak(str(vox.get("reprompt_line") or vox.get("speaking_line") or ""))
                continue
            triggers = set(self._emergency_values)
            if triggers and any(str(item.get("response_value")) in triggers for item in updates):
                try:
                    await self.mcp.batch(fnol_id, updates, route.get("run_id") or "")
                except Exception:
                    pass
                if self._emergency_line:
                    await self.speak(self._emergency_line)
                await self.media.transfer_to_emergency_or_adjuster(
                    call_sid, self.emergency_e164, "emergency"
                )
                return {"status": "TRANSFERRED_EMERGENCY", "fnol_id": fnol_id}
            route = await self.mcp.batch(fnol_id, updates, route.get("run_id") or "")
        if route.get("next_step") == "FinalizeFnolIntake":
            self._apply_voice(route)
            filler = self._directive(route).get("filler_line")
            if filler:
                await self.speak(str(filler))
            finalized = await self.mcp.write(
                "finalize_fnol_intake",
                {
                    "run_id": route.get("run_id") or "",
                    "event_json": {"fnol_id": fnol_id, "next_step": "FinalizeFnolIntake"},
                },
            )
            if not finalized.get("ok"):
                return finalized
            route = await self.mcp.intake(fnol_id)
        label = route.get("write")
        written: dict[str, Any] = {}
        if label:
            written = await self.mcp.write(
                str(label),
                {
                    "run_id": route.get("run_id") or "",
                    "event_json": {"fnol_id": fnol_id, "next_step": route.get("next_step")},
                },
            )
        self._apply_voice(route)
        closing = self._directive(route).get("speaking_line")
        if closing:
            await self.speak(str(closing))
        result = {"status": route.get("next_step"), "fnol_id": fnol_id, "write": written}
        if written.get("claim_id") is not None:
            result["claim_id"] = written["claim_id"]
        return result

    async def _speak_and_listen(self, route: dict[str, Any]) -> dict[str, Any]:
        line = str(self._directive(route).get("speaking_line") or "")
        cancel = asyncio.Event()

        async def playback() -> None:
            self.spoken.append(line)
            await self._say(line, cancel)

        task = asyncio.create_task(playback())
        if self.listen is not None:
            heard = await self.listen(route)
            transcript = str(heard.get("transcript") or "")
            if self._barge_in and self.stt.should_barge(transcript):
                cancel.set()
                await self.media.clear()
        else:
            heard = await self._live_listen(route, cancel)
        await task
        return heard

    async def _live_listen(self, route: dict[str, Any], cancel: asyncio.Event) -> dict[str, Any]:
        pcm = await read_utterance(self.media.incoming_pcm_16k())
        transcript = await self.stt.transcribe(pcm, language=self._language_code) if pcm else ""
        if self._barge_in and self.stt.should_barge(transcript):
            cancel.set()
            await self.media.clear()
        heard = await self.extractor.extract_from_transcript(transcript, route)
        heard["transcript"] = transcript
        return heard

    async def _say(self, text: str, cancel: asyncio.Event) -> None:
        await self.tts.speak(
            text,
            cancel,
            self.media.play_pcm_24k,
            clear=self.media.clear,
            language_code=self._language_code,
            sample_rate_hz=self._sample_rate_hz,
            voice_name=self._voice_name,
        )

    def _directive(self, route: dict[str, Any]) -> dict[str, Any]:
        voice = route.get("voice")
        if isinstance(voice, dict):
            return voice
        legacy = route.get("voxtral")
        return legacy if isinstance(legacy, dict) else {}

    def _apply_voice(self, route: dict[str, Any]) -> None:
        voice = self._directive(route)
        self._voice_name = str(voice.get("voice_name") or voice.get("voice_id") or MAGPIE_VOICE)
        self._language_code = str(voice.get("language_code") or "en-US")
        rate = voice.get("sample_rate_hz", MAGPIE_SAMPLE_RATE_HZ)
        if isinstance(rate, bool):
            rate = MAGPIE_SAMPLE_RATE_HZ
        try:
            self._sample_rate_hz = int(rate)
        except (TypeError, ValueError):
            self._sample_rate_hz = MAGPIE_SAMPLE_RATE_HZ
        self._barge_in = bool(voice.get("barge_in", True))
        self._emergency_values = [str(item) for item in (voice.get("emergency_values") or [])]
        self._emergency_line = str(voice.get("emergency_speaking_line") or "")


VoxtralFnolVoiceSession = CaiiFnolVoiceSession
