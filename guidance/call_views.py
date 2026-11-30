from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.shortcuts import get_object_or_404
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_POST

from . import livekit
from .api import body, error
from .calling import CallError, advance_call, start_call
from .models import CallSession, Enquiry, Suppression


def owned_session(request, session_id):
    return get_object_or_404(CallSession.objects.select_related("enquiry"),
                             pk=session_id, enquiry__created_by=request.user)


@login_required
@require_GET
@never_cache
def session_detail(request, session_id):
    return JsonResponse(owned_session(request, session_id).as_dict())


@login_required
@require_GET
@never_cache
def sessions(request):
    return JsonResponse([session.as_dict() for session in CallSession.objects.select_related("enquiry")
                         .filter(enquiry__created_by=request.user)], safe=False)


@login_required
@require_POST
def start(request, enquiry_id):
    lead = get_object_or_404(Enquiry, pk=enquiry_id, created_by=request.user)
    try:
        session = start_call(lead, body(request).get("language", "auto"))
    except CallError as exc:
        return error(exc.status, str(exc))
    return JsonResponse(session.as_dict(), status=201)


@login_required
@require_POST
def turn(request, session_id):
    session = owned_session(request, session_id)
    fields = body(request)
    try:
        advance_call(session, fields.get("revision"), fields.get("action"), fields.get("text", ""))
    except CallError as exc:
        return error(exc.status, str(exc))
    return JsonResponse(session.as_dict())


@login_required
@require_POST
@never_cache
def livekit_token(request, session_id):
    session = owned_session(request, session_id)
    if not session.data.get("consented_at") or session.state == "closed":
        return error(409, "LiveKit audio is available only after consent and before the call ends.")
    if not session.enquiry.opted_in or Suppression.objects.filter(contact=session.enquiry.contact).exists():
        return error(409, "Call blocked by opt-out.")
    try:
        credentials = livekit.create_room_token(session.pk, request.user.pk)
    except livekit.LiveKitConfigurationError as exc:
        return error(503, str(exc))
    return JsonResponse(credentials)
