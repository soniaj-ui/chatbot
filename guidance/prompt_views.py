from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404
from django.views.decorators.http import require_http_methods, require_POST

from .api import body, error
from .models import AIPrompt


@login_required
@require_http_methods(["GET", "POST"])
def prompts(request):
    if request.method == "GET":
        return JsonResponse([{"id": prompt.id, "name": prompt.name, "instructions": prompt.instructions,
                              "active": prompt.active}
                             for prompt in AIPrompt.objects.filter(owner=request.user)], safe=False)
    fields = body(request)
    name = str(fields.get("name", "")).strip()[:100]
    instructions = str(fields.get("instructions", "")).strip()
    if not name or not instructions:
        return error(422, "Enter a prompt name and instructions.")
    if len(instructions) > 20000:
        return error(422, "Prompt instructions must be 20,000 characters or fewer.")
    with transaction.atomic():
        if fields.get("active") is True:
            AIPrompt.objects.filter(owner=request.user, active=True).update(active=False)
        prompt = AIPrompt.objects.create(owner=request.user, name=name, instructions=instructions,
                                         active=fields.get("active") is True)
    return JsonResponse({"id": prompt.id, "name": prompt.name, "active": prompt.active}, status=201)


@login_required
@require_POST
def activate_prompt(request, prompt_id):
    with transaction.atomic():
        prompt = get_object_or_404(AIPrompt.objects.select_for_update(), pk=prompt_id, owner=request.user)
        AIPrompt.objects.filter(owner=request.user, active=True).exclude(pk=prompt.pk).update(active=False)
        prompt.active = True
        prompt.save(update_fields=["active", "updated_at"])
    return JsonResponse({"id": prompt.id, "active": prompt.active})


@login_required
@require_POST
def update_prompt(request, prompt_id):
    fields = body(request)
    prompt = get_object_or_404(AIPrompt, pk=prompt_id, owner=request.user)
    name = str(fields.get("name", "")).strip()[:100]
    instructions = str(fields.get("instructions", "")).strip()
    if not name or not instructions:
        return error(422, "Enter a prompt name and instructions.")
    if len(instructions) > 20000:
        return error(422, "Prompt instructions must be 20,000 characters or fewer.")
    with transaction.atomic():
        if fields.get("active") is True:
            AIPrompt.objects.filter(owner=request.user, active=True).exclude(pk=prompt.pk).update(active=False)
        prompt.name = name
        prompt.instructions = instructions
        prompt.active = fields.get("active") is True
        prompt.save(update_fields=["name", "instructions", "active", "updated_at"])
    return JsonResponse({"id": prompt.id, "name": prompt.name, "active": prompt.active})


@login_required
@require_POST
def delete_prompt(request, prompt_id):
    prompt = get_object_or_404(AIPrompt, pk=prompt_id, owner=request.user)
    prompt.delete()
    return HttpResponse(status=204)
