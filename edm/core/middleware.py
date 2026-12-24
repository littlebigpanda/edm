from django.conf import settings
from django.http import JsonResponse
from .gate import gate

class ReadOnlyMiddleware:
    def __init__(self, get_response): self.get_response = get_response
    def __call__(self, request):
        if (settings.RUNTIME / 'maintenance.lock').exists() and request.path != '/healthz':
            return JsonResponse({'error':'正在备份维护，请稍后重试'}, status=503)
        if request.path.startswith(('/assets/','/healthz')) or request.path=='/': return self.get_response(request)
        with gate():
            if (settings.RUNTIME / 'maintenance.lock').exists():
                return JsonResponse({'error':'正在备份维护，请稍后重试'}, status=503)
            return self.get_response(request)
