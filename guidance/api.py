import json

from django.http import JsonResponse


def body(request):
    try:
        fields = json.loads(request.body or b"{}")
    except (ValueError, UnicodeDecodeError):
        return {}
    return fields if isinstance(fields, dict) else {}


def error(status, detail):
    return JsonResponse({"detail": detail}, status=status)


