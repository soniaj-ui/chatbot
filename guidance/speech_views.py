import asyncio
import logging

from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.http import HttpResponse
from django.views.decorators.http import require_GET, require_POST

from .api import body, error
from .calling import now

logger = logging.getLogger(__name__)
VOICES = {"en-IN": "en-IN-NeerjaNeural", "ta-IN": "ta-IN-PallaviNeural",
          "te-IN": "te-IN-ShrutiNeural", "hi-IN": "hi-IN-SwaraNeural"}

@login_required
@require_GET
def speech(request):
    """Neural voice for languages the browser cannot speak, such as Tamil in Chrome on Windows."""
    text, language = request.GET.get("text", "").strip()[:1200], request.GET.get("language", "en-IN")
    if not text or language not in VOICES:
        return error(422, "Give text and a supported language")
    try:
        import edge_tts
    except ImportError:
        return error(503, "Install edge-tts for server voices")

    async def synthesise():
        audio = bytearray()
        # Slightly faster than the default voice so a call does not drag.
        async for chunk in edge_tts.Communicate(text, VOICES[language], rate="+10%").stream():
            if chunk["type"] == "audio":
                audio.extend(chunk["data"])
        return bytes(audio)

    try:
        audio = asyncio.run(synthesise())
    except Exception as exc:
        logger.warning("Speech service unavailable (%s). Using browser voice.", type(exc).__name__)
        return error(503, "Speech service unavailable")
    return HttpResponse(audio, content_type="audio/mpeg")


@login_required
@require_POST
def client_log(request):
    """Browser speech events, so a missed voice turn can be diagnosed from client.log."""
    fields = body(request)
    with open(settings.BASE_DIR / "client.log", "a", encoding="utf-8") as log:
        log.write(f"{now()} {str(fields.get('event', ''))[:40]} {str(fields.get('detail', ''))[:500]}\n")
    return HttpResponse(status=204)
