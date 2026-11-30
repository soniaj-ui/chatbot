"""Room-scoped browser credentials and named AI worker dispatch."""
import json
import os
from datetime import timedelta
from uuid import uuid4

AGENT_NAME = "course-counsellor"


class LiveKitConfigurationError(Exception):
    pass


def room_name(session_id, connection_id):
    return f"guidance-call-{session_id}-{connection_id}"


def participant_identity(owner_id):
    return f"user-{owner_id}"


def create_room_token(session_id, owner_id):
    url = os.getenv("LIVEKIT_URL", "").strip()
    key = os.getenv("LIVEKIT_API_KEY", "").strip()
    secret = os.getenv("LIVEKIT_API_SECRET", "").strip()
    if not all((url, key, secret)):
        raise LiveKitConfigurationError("LiveKit is not configured.")
    try:
        from livekit import api
    except ImportError as exc:
        raise LiveKitConfigurationError("Install the LiveKit requirements to enable voice calls.") from exc

    connection_id = uuid4().hex
    room = room_name(session_id, connection_id)
    token = (
        api.AccessToken(key, secret)
        .with_identity(participant_identity(owner_id))
        .with_ttl(timedelta(minutes=5))
        .with_grants(api.VideoGrants(
            room_join=True, room=room, can_publish=True, can_subscribe=True,
            can_publish_data=False, can_publish_sources=["microphone"],
        ))
        .with_room_config(api.RoomConfiguration(
            max_participants=2, departure_timeout=15,
            agents=[api.RoomAgentDispatch(
                agent_name=AGENT_NAME,
                metadata=json.dumps({"session_id": session_id, "owner_id": owner_id,
                                     "connection_id": connection_id}),
            )],
        ))
        .to_jwt()
    )
    if url.startswith("https://"):
        url = "wss://" + url[len("https://"):]
    elif url.startswith("http://"):
        url = "ws://" + url[len("http://"):]
    return {"url": url, "token": token}
