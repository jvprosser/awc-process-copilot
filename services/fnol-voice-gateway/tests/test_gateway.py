"""Mocked telephony and Cloudera AI Inference speech calls. No network."""

from __future__ import annotations

import asyncio
import base64
import struct

from fnol_voice_gateway.fnol_session import CaiiFnolVoiceSession, VoxtralFnolVoiceSession
from fnol_voice_gateway.telephony_ws import TwilioMediaStreamAdapter
from fnol_voice_gateway.voxtral_clients import (
    EXTRACTOR_MODEL,
    MAGPIE_SAMPLE_RATE_HZ,
    MAGPIE_TTS_MULTILINGUAL,
    MAGPIE_VOICE,
    CaiiSlotExtractor,
    MagpieTTSClient,
    ParakeetSTT,
    chunk_spoken,
    pcm_to_wav,
    wav_to_pcm,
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


STT_URL = "https://caii.example/namespaces/serving-default/endpoints/parakeet-1-1b/v1"
TTS_URL = "https://caii.example/namespaces/serving-default/endpoints/magpie-tts-multilingual/v1"
LLM_URL = "https://caii.example/namespaces/serving-default/endpoints/nemotron/v1"


def test_parakeet_and_magpie_call_cloudera_ai_inference():
    pcm = b"\x01\x00\x02\x00"
    stt = ParakeetSTT(STT_URL, token="knox-jwt")
    request = stt.transcription_request(pcm)
    assert "model" not in request["fields"]
    assert request["url"] == f"{STT_URL}/audio/transcriptions"
    assert request["fields"] == {"language": "en-US"}
    filename, wav, content_type = request["file"]
    assert filename == "caller.wav"
    assert content_type == "audio/wav"
    assert wav == pcm_to_wav(pcm)
    assert stt.should_barge("ye") is False
    assert stt.should_barge("yes") is True

    calls = []

    async def post(url, headers, fields, file):
        calls.append((url, headers, fields, file))
        if url.endswith("/audio/transcriptions"):
            return b'{"text": "no injury"}'
        return pcm_to_wav(b"\x03\x04", MAGPIE_SAMPLE_RATE_HZ)

    async def run():
        heard = await ParakeetSTT(STT_URL, token="knox-jwt", post=post).transcribe(pcm)
        played = []

        async def send_audio(audio):
            played.append(audio)

        tts = MagpieTTSClient(TTS_URL, token="knox-jwt", voice_id="us_sarah_neutral", post=post)
        assert tts.strip_spoken("Hello [pace=fast] [emotion=calm] 🌟") == "Hello"
        await tts.speak("Are you safe?", asyncio.Event(), send_audio)
        return heard, played

    heard, played = asyncio.run(run())
    assert heard == "no injury"
    assert played == [b"\x03\x04"]
    assert wav_to_pcm(pcm_to_wav(b"\x03\x04", MAGPIE_SAMPLE_RATE_HZ)) == b"\x03\x04"
    synth = calls[1]
    assert synth[0] == f"{TTS_URL}/audio/synthesize"
    assert synth[1]["Authorization"] == "Bearer knox-jwt"
    assert synth[2]["voice"] == MAGPIE_VOICE
    assert synth[2]["language"] == "en-US"
    assert synth[2]["encoding"] == "LINEAR_PCM"
    assert synth[2]["sample_rate_hz"] == str(MAGPIE_SAMPLE_RATE_HZ)
    assert synth[2]["text"] == "Are you safe?"
    assert MagpieTTSClient(TTS_URL).synthesize_request("hi")["model"] == MAGPIE_TTS_MULTILINGUAL

    route = {
        "checkpoint_key": "slot_a",
        "voice": {
            "collectible_checkpoints": [
                {"checkpoint_key": "slot_a", "allowed_values": ["YES"], "checkpoint_prompt": "Say yes."},
                {"checkpoint_key": "slot_b", "checkpoint_prompt": "Say the date.", "extractor_hint": "Use YYYY-MM-DD."},
            ]
        },
    }
    extractor = CaiiSlotExtractor(LLM_URL, token="knox-jwt")
    assert asyncio.run(extractor.extract_from_transcript("   ", route)) == {
        "updates": [],
        "needs_clarification": True,
    }
    body = extractor.completion_request("yes tomorrow", route)["body"]
    assert body["model"] == EXTRACTOR_MODEL
    assert body["temperature"] == 0.0
    assert [message["role"] for message in body["messages"]] == ["system", "user"]
    assert body["messages"][1]["content"] == "yes tomorrow"
    tool = body["tools"][0]["function"]
    assert tool["name"] == "submit_checkpoints"
    assert tool["parameters"]["properties"]["updates"]["items"]["properties"]["checkpoint_key"]["enum"] == [
        "slot_a",
        "slot_b",
    ]
    assert "YYYY-MM-DD." in body["messages"][0]["content"]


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
                "voice": {
                    "speaking_line": "Are you safe?",
                    "emergency_values": ["EMERGENCY_911"],
                    "emergency_speaking_line": "Stay on the line.",
                },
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

        async def post(url, headers, fields, file):
            return b"\x00\x00"

        tts = MagpieTTSClient(TTS_URL, token="knox-jwt", post=post)
        session = VoxtralFnolVoiceSession(mcp, media, listen=listen, tts=tts)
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
    assert dial["twiml"] == "<Response><Dial>+18005550199</Dial></Response>"
    assert dial["call_sid"] == "CA1"


def _pcm(samples: int, amplitude: int) -> bytes:
    return struct.pack("<" + "h" * samples, *([amplitude] * samples))


def test_magpie_uses_route_rate_chunks_and_stops_mid_frame():
    long_line = "This is a sentence. " * 120
    assert len(long_line) > 1800
    assert all(len(part) <= 1800 for part in chunk_spoken(long_line))
    assert len(chunk_spoken(long_line)) > 1
    wrapped = "<speak>" + ("Alpha. " * 300) + "</speak>"
    parts = chunk_spoken(wrapped)
    assert all(part.startswith("<speak>") and part.endswith("</speak>") for part in parts)
    assert all(len(part) <= 1800 for part in parts)

    calls = []

    async def post(url, headers, fields, file):
        calls.append(fields)
        return pcm_to_wav(b"\x01\x00" * 8000, 48000)

    async def run():
        played = []
        cancel = asyncio.Event()

        async def send_audio(audio):
            played.append(audio)
            cancel.set()

        cleared = []

        async def clear():
            cleared.append(True)

        await MagpieTTSClient(TTS_URL, token="knox-jwt", post=post).speak(
            "Hello there.",
            cancel,
            send_audio,
            language_code="en-US",
            sample_rate_hz=48000,
            voice_name="Magpie-Multilingual.EN-US.Aria.Calm",
            clear=clear,
        )
        return played, cleared

    played, cleared = asyncio.run(run())
    assert calls[0]["sample_rate_hz"] == "48000"
    assert calls[0]["language"] == "en-US"
    assert calls[0]["voice"] == "Magpie-Multilingual.EN-US.Aria.Calm"
    assert "model" not in calls[0]
    assert len(played) == 1
    assert cleared == [True]


def test_live_turn_transcribes_extracts_and_respects_barge_in():
    speech = _pcm(320, 2000)
    silence = _pcm(12000, 0)

    class LiveMcp:
        def __init__(self, barge):
            self.calls = []
            self.barge = barge

        async def write(self, label, params):
            self.calls.append(label)
            return {"ok": True, "fnol_id": 89}

        async def intake(self, fnol_id):
            self.calls.append("intake")
            return {
                "checkpoint_key": "slot_a",
                "coworker": None,
                "run_id": "run-live",
                "voice": {
                    "speaking_line": "Hello.",
                    "language_code": "en-US",
                    "sample_rate_hz": 22050,
                    "barge_in": self.barge,
                    "collectible_checkpoints": [
                        {"checkpoint_key": "slot_a", "allowed_values": ["YES"], "checkpoint_prompt": "Say yes."}
                    ],
                },
            }

        async def batch(self, fnol_id, updates, run_id):
            self.calls.append(("batch", updates))
            return {"coworker": "agent", "next_step": "Done", "run_id": run_id}

    async def run(barge_in):
        sent = []

        async def send(frame):
            sent.append(frame)

        media = TwilioMediaStreamAdapter(send)
        media.stream_sid = "MZ9"
        await media.incoming_pcm_16k().put(speech)
        await media.incoming_pcm_16k().put(silence)
        forms = []
        json_calls = []

        async def post_form(url, headers, fields, file):
            forms.append((url, fields, file))
            if url.endswith("/audio/transcriptions"):
                return b'{"text": "yes please"}'
            return pcm_to_wav(b"\x00\x00", 22050)

        async def post_json(url, headers, body):
            json_calls.append((url, body))
            return (
                b'{"choices":[{"message":{"tool_calls":[{"function":{"name":"submit_checkpoints",'
                b'"arguments":"{\\"updates\\":[{\\"checkpoint_key\\":\\"slot_a\\",\\"response_value\\":\\"YES\\"}],'
                b'\\"needs_clarification\\":false}"}}]}}]}'
            )

        mcp = LiveMcp(barge_in)
        route_voice = mcp
        session = CaiiFnolVoiceSession(
            route_voice,
            media,
            stt=ParakeetSTT(STT_URL, token="knox-jwt", post=post_form),
            tts=MagpieTTSClient(TTS_URL, token="knox-jwt", post=post_form),
            extractor=CaiiSlotExtractor(LLM_URL, token="knox-jwt", post=post_json),
        )
        if not barge_in:
            session.listen = None
        result = await session.start_and_run_call(1, 2, 89)
        return mcp, forms, json_calls, media, result

    mcp, forms, json_calls, media, result = asyncio.run(run(True))
    assert result["status"] == "Done"
    assert mcp.calls[0] == "intake"
    assert mcp.calls[1][0] == "batch"
    assert mcp.calls[1][1][0]["response_value"] == "YES"
    stt_call = next(item for item in forms if item[0].endswith("/audio/transcriptions"))
    assert stt_call[1] == {"language": "en-US"}
    assert "model" not in stt_call[1]
    assert json_calls[0][0] == f"{LLM_URL}/chat/completions"
    assert json_calls[0][1]["model"] == EXTRACTOR_MODEL
    assert json_calls[0][1]["temperature"] == 0.0
    enum = json_calls[0][1]["tools"][0]["function"]["parameters"]["properties"]["updates"]["items"]["properties"][
        "checkpoint_key"
    ]["enum"]
    assert enum == ["slot_a"]
    assert any(frame.get("event") == "clear" for frame in media.outbound)

    _mcp, _forms, _json_calls, quiet, _result = asyncio.run(run(False))
    assert not any(frame.get("event") == "clear" for frame in quiet.outbound)
