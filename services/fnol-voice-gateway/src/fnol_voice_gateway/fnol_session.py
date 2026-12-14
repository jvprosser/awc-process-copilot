"""One phone call: draft, slot loop, finalize, then a single re-intake."""

from __future__ import annotations

import asyncio
from typing import Any, Awaitable, Callable

from fnol_voice_gateway.telephony_ws import TwilioMediaStreamAdapter
from fnol_voice_gateway.voxtral_clients import VoxtralRealtimeSTT, VoxtralTTSClient

ListenFn = Callable[[dict[str, Any]], Awaitable[dict[str, Any]]]
SpeakFn = Callable[[str], Awaitable[None]]


class VoxtralFnolVoiceSession:
    def __init__(
        self,
        mcp: Any,
        media: TwilioMediaStreamAdapter,
        *,
        listen: ListenFn,
        speak: SpeakFn | None = None,
        emergency_e164: str = "+1911",
        stt: VoxtralRealtimeSTT | None = None,
        tts: VoxtralTTSClient | None = None,
    ) -> None:
        self.mcp = mcp
        self.media = media
        self.listen = listen
        self.speak = speak or self._default_speak
        self.emergency_e164 = emergency_e164
        self.stt = stt or VoxtralRealtimeSTT()
        self.tts = tts or VoxtralTTSClient()
        self.spoken: list[str] = []

    async def _default_speak(self, text: str) -> None:
        self.spoken.append(text)
        cancel = asyncio.Event()
        await self.tts.speak(text, cancel, self.media.play_pcm_24k)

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
            heard = await self._speak_and_listen(route)
            updates = list(heard.get("updates") or [])
            if heard.get("needs_clarification") or not updates:
                vox = route.get("voxtral") or {}
                await self.speak(str(vox.get("reprompt_line") or vox.get("speaking_line") or ""))
                continue
            if any(str(item.get("response_value")) == "EMERGENCY_911" for item in updates):
                try:
                    await self.mcp.batch(fnol_id, updates, route.get("run_id") or "")
                except Exception:
                    pass
                await self.speak("If you need emergency help, stay on the line. I am transferring you.")
                await self.media.transfer_to_emergency_or_adjuster(
                    call_sid, self.emergency_e164, "EMERGENCY_911"
                )
                return {"status": "TRANSFERRED_EMERGENCY", "fnol_id": fnol_id}
            route = await self.mcp.batch(fnol_id, updates, route.get("run_id") or "")
        if route.get("next_step") == "FinalizeFnolIntake":
            filler = (route.get("voxtral") or {}).get("filler_line")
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
        closing = (route.get("voxtral") or {}).get("speaking_line")
        if closing:
            await self.speak(str(closing))
        result = {"status": route.get("next_step"), "fnol_id": fnol_id, "write": written}
        if written.get("claim_id") is not None:
            result["claim_id"] = written["claim_id"]
        return result

    async def _speak_and_listen(self, route: dict[str, Any]) -> dict[str, Any]:
        vox = route.get("voxtral") or {}
        line = str(vox.get("speaking_line") or "")
        cancel = asyncio.Event()

        async def playback() -> None:
            self.spoken.append(line)
            await self.tts.speak(line, cancel, self.media.play_pcm_24k)

        task = asyncio.create_task(playback())
        heard = await self.listen(route)
        transcript = str(heard.get("transcript") or "")
        if self.stt.should_barge(transcript):
            cancel.set()
            await self.media.clear()
        await task
        return heard
