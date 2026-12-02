"""Answers the health check before any other middleware runs."""

from apps.core.views import healthz


def health_check(get_response):
    """
    `/healthz` is answered here, first, so App Platform's health check works: it calls the container by its internal
    IP address over plain HTTP, which the host check (ALLOWED_HOSTS) and the HTTPS redirect would otherwise refuse.
    The answer says only whether the database is reachable.
    """

    def middleware(request):
        if request.path == "/healthz":
            return healthz(request)
        return get_response(request)

    return middleware
