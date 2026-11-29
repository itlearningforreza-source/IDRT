"""
Security hardening middleware.

- SecureHeadersMiddleware: standard security response headers.
- OriginCheckMiddleware: CSRF defense-in-depth for unsafe methods by validating Origin/Referer.
- RequestSizeLimitMiddleware: reject oversized request bodies.

Authentication uses `Authorization: Bearer` headers (not ambient cookies), which already
prevents classic CSRF; Origin validation adds defense-in-depth.
"""
from __future__ import annotations

from urllib.parse import urlparse

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.types import ASGIApp

UNSAFE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}


class SecureHeadersMiddleware(BaseHTTPMiddleware):
    def __init__(self, app: ASGIApp, *, hsts: bool = True, csp: str | None = None) -> None:
        super().__init__(app)
        self.hsts = hsts
        self.csp = csp or (
            "default-src 'self'; "
            "script-src 'self'; "
            "style-src 'self' 'unsafe-inline'; "
            "img-src 'self' data:; "
            "font-src 'self'; "
            "connect-src 'self'; "
            "frame-ancestors 'none'; "
            "base-uri 'self'; "
            "form-action 'self'"
        )

    async def dispatch(self, request: Request, call_next):
        response: Response = await call_next(request)
        headers = response.headers
        headers.setdefault("X-Content-Type-Options", "nosniff")
        headers.setdefault("X-Frame-Options", "DENY")
        headers.setdefault("Referrer-Policy", "no-referrer")
        headers.setdefault("X-XSS-Protection", "0")
        headers.setdefault("Permissions-Policy", "geolocation=(), microphone=(), camera=(), payment=()")
        headers.setdefault("Cross-Origin-Opener-Policy", "same-origin")
        headers.setdefault("Cross-Origin-Resource-Policy", "same-origin")
        # API responses should not be cached by shared caches
        if request.url.path.startswith(("/api/", "/health")):
            headers["Cache-Control"] = "no-store"
        if self.hsts and request.url.scheme == "https":
            headers.setdefault("Strict-Transport-Security", "max-age=63072000; includeSubDomains; preload")
        # Content-Security-Policy for HTML pages (API JSON unaffected)
        if "Content-Security-Policy" not in headers:
            headers["Content-Security-Policy"] = self.csp
        return response


class OriginCheckMiddleware(BaseHTTPMiddleware):
    """CSRF defense: reject unsafe cross-origin requests."""

    def __init__(self, app: ASGIApp, allowed_origins: list[str] | None = None) -> None:
        super().__init__(app)
        self.allowed_origins = set(o.rstrip("/") for o in (allowed_origins or []))

    async def dispatch(self, request: Request, call_next):
        if request.method in UNSAFE_METHODS:
            origin = request.headers.get("origin")
            referer = request.headers.get("referer")
            # If no Origin/Referer (non-browser clients like curl), allow; browsers always send Origin on unsafe.
            if origin or referer:
                source = origin or referer
                parsed = urlparse(source)
                source_origin = f"{parsed.scheme}://{parsed.netloc}".rstrip("/")
                # same-origin allowed
                request_origin = f"{request.url.scheme}://{request.url.netloc}".rstrip("/")
                if source_origin != request_origin and source_origin not in self.allowed_origins:
                    return JSONResponse(
                        status_code=403,
                        content={"error": "CSRF check failed: cross-origin request blocked", "status_code": 403},
                    )
        return await call_next(request)


class RequestSizeLimitMiddleware(BaseHTTPMiddleware):
    def __init__(self, app: ASGIApp, max_body_bytes: int = 1_000_000) -> None:
        super().__init__(app)
        self.max_body_bytes = max_body_bytes

    async def dispatch(self, request: Request, call_next):
        content_length = request.headers.get("content-length")
        if content_length is not None:
            try:
                if int(content_length) > self.max_body_bytes:
                    return JSONResponse(
                        status_code=413,
                        content={"error": "Request body too large", "status_code": 413},
                    )
            except ValueError:
                return JSONResponse(status_code=400, content={"error": "Invalid Content-Length", "status_code": 400})
        return await call_next(request)
