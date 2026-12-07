"""Request id: dibaca dari X-Request-ID bila valid, selain itu dibuat baru."""

import re
import uuid

from starlette.middleware.base import BaseHTTPMiddleware

_VALID_ID = re.compile(r"^[A-Za-z0-9-]{1,64}$")


class RequestIdMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request, call_next):
        incoming = request.headers.get("X-Request-ID", "")
        request.state.request_id = incoming if _VALID_ID.match(incoming) else uuid.uuid4().hex
        response = await call_next(request)
        response.headers["X-Request-ID"] = request.state.request_id
        return response
