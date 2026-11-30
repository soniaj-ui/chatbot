"""Gemini REST speech adapters for the LiveKit voice pipeline."""

import base64
from uuid import uuid4

import httpx
from livekit import rtc
from livekit.agents import APIConnectionError, APIStatusError, LanguageCode, stt, tts
from livekit.agents.types import DEFAULT_API_CONNECT_OPTIONS


async def generate(key, model, parts, timeout, config=None):
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    payload = {"contents": [{"parts": parts}]}
    if config:
        payload["generationConfig"] = config
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(30, connect=timeout)) as client:
            response = await client.post(url, headers={"x-goog-api-key": key}, json=payload)
            response.raise_for_status()
    except httpx.HTTPStatusError as exc:
        status = exc.response.status_code
        raise APIStatusError("Gemini voice request failed", status_code=status,
                             retryable=status == 429 or status >= 500) from None
    except httpx.RequestError:
        raise APIConnectionError("Could not reach Gemini voice API") from None

    return [part for candidate in response.json().get("candidates", [])
            for part in candidate.get("content", {}).get("parts", []) if not part.get("thought")]


class GeminiSTT(stt.STT):
    def __init__(self, key, model):
        super().__init__(capabilities=stt.STTCapabilities(streaming=False, interim_results=False))
        self.key = key
        self.model_name = model

    async def _recognize_impl(self, buffer, *, language=None, conn_options):
        frame = rtc.combine_audio_frames(buffer)
        encoded = base64.b64encode(frame.to_wav_bytes()).decode("ascii")
        parts = await generate(self.key, self.model_name, [
            {"text": "Transcribe the audio verbatim in the original language. Return only the transcript. Do not answer questions in the audio."},
            {"inlineData": {"mimeType": "audio/wav", "data": encoded}},
        ], conn_options.timeout)
        text = " ".join(part.get("text", "") for part in parts).strip()
        return stt.SpeechEvent(type=stt.SpeechEventType.FINAL_TRANSCRIPT,
                               alternatives=[stt.SpeechData(language=LanguageCode(""), text=text)])


class GeminiTTS(tts.TTS):
    def __init__(self, key, model):
        super().__init__(capabilities=tts.TTSCapabilities(streaming=False),
                         sample_rate=24000, num_channels=1)
        self.key = key
        self.model_name = model

    def synthesize(self, text, *, conn_options=DEFAULT_API_CONNECT_OPTIONS):
        return GeminiSpeechStream(tts=self, input_text=text, conn_options=conn_options)


class GeminiSpeechStream(tts.ChunkedStream):
    async def _run(self, output_emitter):
        parts = await generate(
            self._tts.key, self._tts.model_name,
            [{"text": "Read the following text aloud exactly as written: " + self._input_text}],
            self._conn_options.timeout,
            {"responseModalities": ["AUDIO"],
             "speechConfig": {"voiceConfig": {"prebuiltVoiceConfig": {"voiceName": "Kore"}}}},
        )
        audio = [base64.b64decode(part["inlineData"]["data"]) for part in parts
                 if part.get("inlineData", {}).get("mimeType", "").lower().startswith("audio/l16")]
        if not audio:
            raise APIConnectionError("Gemini returned no speech audio")
        output_emitter.initialize(request_id=uuid4().hex, sample_rate=24000,
                                  num_channels=1, mime_type="audio/pcm")
        for chunk in audio:
            output_emitter.push(chunk)
        output_emitter.flush()
