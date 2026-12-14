"""Mocked telephony and Voxtral payloads. No network."""

from __future__ import annotations

import asyncio
import base64

from fnol_voice_gateway.fnol_session import VoxtralFnolVoiceSession
from fnol_voice_gateway.telephony_ws import TwilioMediaStreamAdapter
from fnol_voice_gateway.voxtral_clients import (
    VoxtralConfig,
    VoxtralRealtimeSTT,
    VoxtralSlotExtractor,
    VoxtralTTSClient,
)


def test_twilio_queues_pcm_and_clears_on_barge():
    sent = []

    async def send(frame):
        sent.append(frame)

    media = TwilioMediaStreamAdapter(send)

    async def run():
        await media.handle({"event": "start", "start": {"streamSid": "MZ1"}})
        await media.handle(
            {
                "event": "media",
                "streamSid": "MZ1",
                "media": {"payload": base64.b64encode(b"\x01\x02").decode("ascii")},
            }
        )
        await media.handle({"event": "stop"})
        first = await media.incoming_pcm_16k().get()
        second = await media.incoming_pcm_16k().get()
        await media.play_pcm_24k(b"\x03\x04")
        await media.clear()
        return first, second

    first, second = asyncio.run(run())
    assert first == b"\x01\x02"
    assert second is None
    assert sent[-1] == {"event": "clear", "streamSid": "MZ1"}


def test_path_a_and_path_b_payloads():
    stt = VoxtralRealtimeSTT()
    update = stt.session_update(
        {"target_streaming_delay_ms": 240, "context_bias": [f"w{i}" for i in range(120)]}
    )
    assert update["session"]["input_audio_format"] == {"type": "pcm_s16le", "rate": 16000}
    assert len(update["session"]["context_bias"]) == 100
    assert "diarize" not in update["session"]["turn_detection"]
    text = stt.consume_events(
        [
            {"type": "transcription.text.delta", "delta": "ye"},
            {"type": "transcription.text.delta", "delta": "s"},
        ]
    )
    assert text == "yes"
    assert stt.should_barge("ye") is False
    assert stt.should_barge(text) is True

    tts = VoxtralTTSClient()
    spoken = tts.session_update("us_sarah_neutral")
    assert spoken["session"]["voice"] == "us_sarah_neutral"
    assert spoken["session"]["output_audio_format"]["rate"] == 24000
    path_b = VoxtralTTSClient(VoxtralConfig.path_b())
    assert path_b.strip_spoken("Hello [pace=fast] [emotion=calm] 🌟") == "Hello"

    body = VoxtralSlotExtractor(VoxtralConfig.path_b()).path_b_request("AAAA")
    assert body["temperature"] == 0.2
    assert body["top_p"] == 0.95
    assert [message["role"] for message in body["messages"]] == ["user"]
    assert body["tools"][0]["function"]["name"] == "submit_fnol_checkpoints"


class _Mcp:
    def __init__(self):
        self.calls = []

    async def write(self, label, params):
        self.calls.append(label)
        if label == "create_draft_fnol":
            return {"ok": True, "fnol_id": 89, "fnol_number": "FNOL-2026-00089"}
        if label == "convert_fnol_to_claim":
            return {"ok": True, "claim_id": 80089}
        return {"ok": True}

    async def intake(self, fnol_id):
        self.calls.append("intake")
        if self.calls.count("intake") == 1:
            return {
                "checkpoint_key": "caller_safe_and_injuries",
                "coworker": None,
                "next_step": "CollectCallerSafety",
                "run_id": "run-1",
                "voxtral": {"speaking_line": "Are you safe?"},
            }
        return {
            "next_step": "ConvertFnolToClaim",
            "coworker": "FNOL Voice Agent",
            "write": "convert_fnol_to_claim",
            "run_id": "run-2",
            "voxtral": {"speaking_line": "Opening a claim."},
        }

    async def batch(self, fnol_id, updates, run_id):
        self.calls.append("batch")
        return {
            "next_step": "FinalizeFnolIntake",
            "coworker": "FNOL Voice Agent",
            "write": "finalize_fnol_intake",
            "run_id": run_id,
            "voxtral": {"filler_line": "One moment.", "speaking_line": "Saving."},
        }


def test_draft_finalize_then_one_intake_and_emergency_transfer():
    async def scenario(updates, fnol_id):
        mcp = _Mcp()

        async def send(frame):
            return None

        media = TwilioMediaStreamAdapter(send)
        media.stream_sid = "MZ1"

        async def listen(route):
            return {"updates": updates, "transcript": "yes I am safe", "needs_clarification": False}

        session = VoxtralFnolVoiceSession(mcp, media, listen=listen)
        result = await session.start_and_run_call(1001, 201, fnol_id, call_sid="CA1")
        return mcp.calls, result, media

    calls, result, media = asyncio.run(
        scenario(
            [{"checkpoint_key": "caller_safe_and_injuries", "response_value": "NO_INJURY"}],
            None,
        )
    )
    assert calls[0] == "create_draft_fnol"
    finalize_at = calls.index("finalize_fnol_intake")
    intakes = [idx for idx, name in enumerate(calls) if name == "intake"]
    assert finalize_at < intakes[-1]
    assert calls.count("intake") == 2
    assert result["claim_id"] == 80089
    assert any(frame.get("event") == "clear" for frame in media.outbound)

    calls, result, media = asyncio.run(
        scenario(
            [{"checkpoint_key": "caller_safe_and_injuries", "response_value": "EMERGENCY_911"}],
            89,
        )
    )
    assert result["status"] == "TRANSFERRED_EMERGENCY"
    assert "finalize_fnol_intake" not in calls
    dial = media.call_control.calls[0]
    assert dial["twiml"] == "<Response><Dial>+1911</Dial></Response>"
    assert dial["call_sid"] == "CA1"
