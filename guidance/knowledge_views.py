from django.contrib.auth.decorators import login_required
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404
from django.views.decorators.http import require_http_methods, require_POST

from . import knowledge
from .api import error
from .models import KnowledgeDocument


@login_required
@require_http_methods(["GET", "POST"])
def knowledge_documents(request):
    if request.method == "GET":
        return JsonResponse([{"id": document.id, "title": document.title,
                              "uploaded_at": document.uploaded_at.isoformat()}
                             for document in KnowledgeDocument.objects.filter(owner=request.user)], safe=False)
    uploaded = request.FILES.get("document")
    if uploaded is None:
        return error(422, "Choose a TXT, Markdown or PDF document.")
    try:
        content = knowledge.extract_text(uploaded)
    except (ValueError, UnicodeDecodeError) as exc:
        return error(422, str(exc))
    title = str(uploaded.name).replace("\\", "/").rsplit("/", 1)[-1][:200]
    document = KnowledgeDocument.objects.create(owner=request.user, title=title, content=content)
    return JsonResponse({"id": document.id, "title": document.title}, status=201)


@login_required
@require_POST
def delete_knowledge_document(request, document_id):
    document = get_object_or_404(KnowledgeDocument, pk=document_id, owner=request.user)
    document.delete()
    return HttpResponse(status=204)
