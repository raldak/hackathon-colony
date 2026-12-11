from django.http import HttpResponse


class HealthCheckMiddleware:
    """Answer load-balancer health checks first: an AWS ALB sends the task's IP as the Host
    header, which ALLOWED_HOSTS would otherwise reject."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.path == "/healthz":
            return HttpResponse("ok", content_type="text/plain")
        return self.get_response(request)
