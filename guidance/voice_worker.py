"""LiveKit agent process. Run with python -m guidance.voice_worker dev."""
import asyncio
import json
import os

import django
from asgiref.sync import sync_to_async
from django.db import close_old_connections
from django.db.models import Exists, OuterRef

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "telecaller.settings")
django.setup()

from livekit.agents import Agent, AgentServer, AgentSession, JobContext, StopResponse, cli, room_io
from livekit.plugins import silero

from .calling import CallError, advance_call
from .gemini_voice import GeminiSTT, GeminiTTS
from .livekit import AGENT_NAME, participant_identity, room_name
from .models import CallSession, Suppression

server = AgentServer()


def get_active_call(session_id, owner_id):
    call = (CallSession.objects.select_related("enquiry")
            .filter(pk=session_id, enquiry__created_by_id=owner_id, enquiry__opted_in=True)
            .filter(~Exists(Suppression.objects.filter(contact=OuterRef("enquiry__contact"))))
            .exclude(state__in=["consent", "closed"]).first())
    return call if call and call.data.get("consented_at") else None


def record_voice_turn(session_id, owner_id, text):
    close_old_connections()
    try:
        call = get_active_call(session_id, owner_id)
        if call is None:
            return "", True
        before = len(call.data["messages"])
        call.data["mode"] = "livekit"
        try:
            advance_call(call, call.revision, "message", text)
        except CallError as exc:
            if exc.status != 409:
                raise
            return "", get_active_call(session_id, owner_id) is None
        replies = [message["text"] for message in call.data["messages"][before:]
                   if message["role"] == "assistant"]
        return " ".join(replies), call.state == "closed"
    finally:
        close_old_connections()


class Counsellor(Agent):
    def __init__(self, context, call):
        super().__init__(instructions=call.data["prompt_text"])
        self.context = context
        self.call_id = call.pk
        self.owner_id = call.enquiry.created_by_id
        self.closing = False

    async def on_user_turn_completed(self, turn_ctx, new_message):
        text = (new_message.text_content or "").strip()
        if self.closing or not text:
            raise StopResponse()
        reply, self.closing = await sync_to_async(record_voice_turn)(
            self.call_id, self.owner_id, text)
        speech = self.session.say(reply, allow_interruptions=False) if reply else None
        if self.closing:
            asyncio.create_task(self.finish(speech))
        raise StopResponse()

    async def finish(self, speech):
        try:
            if speech is not None:
                await asyncio.wait_for(speech.wait_for_playout(), timeout=45)
        except TimeoutError:
            pass
        finally:
            self.context.shutdown(reason="Call ended")


def voice_session(vad):
    key = os.getenv("GEMINI_API_KEY", "").strip()
    if not key:
        raise RuntimeError("Set GEMINI_API_KEY in .env to use live voice.")
    return AgentSession(
        stt=GeminiSTT(key, os.getenv("GEMINI_STT_MODEL", "gemini-flash-lite-latest")),
        tts=GeminiTTS(key, os.getenv("GEMINI_TTS_MODEL", "gemini-3.1-flash-tts-preview")),
        vad=vad,
    )


def prewarm(process):
    process.userdata["vad"] = silero.VAD.load()


server.setup_fnc = prewarm


@server.rtc_session(agent_name=AGENT_NAME)
async def entrypoint(ctx: JobContext):
    try:
        metadata = json.loads(ctx.job.metadata)
        session_id, owner_id = int(metadata["session_id"]), int(metadata["owner_id"])
        connection_id = metadata["connection_id"]
    except (KeyError, ValueError, TypeError):
        ctx.shutdown(reason="Invalid call metadata")
        return
    if ctx.job.room.name != room_name(session_id, connection_id):
        ctx.shutdown(reason="Invalid room")
        return
    call = await sync_to_async(get_active_call)(session_id, owner_id)
    if call is None or not call.data.get("prompt_text"):
        ctx.shutdown(reason="Call is unavailable")
        return

    session = voice_session(ctx.proc.userdata["vad"])
    await session.start(
        agent=Counsellor(ctx, call), room=ctx.room,
        room_options=room_io.RoomOptions(
            participant_identity=participant_identity(owner_id), text_input=False, text_output=False,
        ),
    )


if __name__ == "__main__":
    cli.run_app(server)
