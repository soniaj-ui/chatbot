from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.shortcuts import render
from django.views.decorators.csrf import ensure_csrf_cookie
from django.views.decorators.http import require_GET, require_http_methods

from . import ai
from .api import body, error
from .models import Enquiry, Suppression


@login_required
@ensure_csrf_cookie
@require_GET
def dashboard(request):
    return render(request, "guidance/dashboard.html")


@login_required
@require_GET
def catalogue(request):
    return JsonResponse({"sample": True, "version": ai.CATALOGUE_VERSION, "courses": ai.CATALOGUE})


@login_required
@require_http_methods(["GET", "POST"])
def enquiries(request):
    if request.method == "POST":
        fields = body(request)
        name = str(fields.get("name", "")).strip()[:100]
        contact = str(fields.get("contact", "")).strip().lstrip("+")[:30]
        if not name or not contact:
            return error(422, "Enter a student name and phone number")
        lead = Enquiry.objects.create(created_by=request.user, name=name, contact=contact,
                                      interest=str(fields.get("interest", "")).strip()[:150],
                                      opted_in=fields.get("opted_in") is True)
        return JsonResponse({"id": lead.id}, status=201)
    suppressed = set(Suppression.objects.values_list("contact", flat=True))
    return JsonResponse([{"id": lead.id, "name": lead.name, "interest": lead.interest,
                          "contact": "••••" + lead.contact[-4:], "opted_in": lead.opted_in,
                          "suppressed": lead.contact in suppressed}
                         for lead in Enquiry.objects.filter(created_by=request.user).order_by("-id")], safe=False)
