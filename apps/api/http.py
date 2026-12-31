import asyncio
import time
from uuid import UUID, uuid4

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from inferencegrid.errors import ServiceError
from inferencegrid.observability.logging import correlation_id, log_request
from pydantic import BaseModel
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from starlette.exceptions import HTTPException
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

BODY_SECONDS = 10
MAX_BYTES = 256 * 1024


class ErrorDetail(BaseModel):
    code: str
    message: str
    fields: list[dict[str, str]]
    retryable: bool
    correlation_id: UUID


class ErrorEnvelope(BaseModel):
    error: ErrorDetail


def failure(
    status: int, code: str, message: str, fields: list[dict[str, str]] | None = None
) -> JSONResponse:
    envelope = ErrorEnvelope(
        error=ErrorDetail(
            code=code,
            message=message,
            fields=fields or [],
            retryable=status in (429, 503),
            correlation_id=correlation_id.get(),
        )
    )
    return JSONResponse(
        envelope.model_dump(mode="json"),
        status_code=status,
        headers={"Retry-After": "60"} if status == 429 else None,
    )


def register_errors(app: FastAPI) -> None:
    @app.exception_handler(ServiceError)
    async def service_error(request: Request, exc: ServiceError) -> JSONResponse:
        return failure(exc.status, exc.code, exc.message)

    @app.exception_handler(HTTPException)
    async def protocol_error(request: Request, exc: HTTPException) -> JSONResponse:
        codes = {404: "NOT_FOUND", 405: "METHOD_NOT_ALLOWED", 400: "INVALID_REQUEST"}
        return failure(
            exc.status_code, codes.get(exc.status_code, "HTTP_ERROR"), "Request rejected."
        )

    @app.exception_handler(RequestValidationError)
    async def validation(request: Request, exc: RequestValidationError) -> JSONResponse:
        errors = exc.errors()
        if any(e["type"] == "json_invalid" for e in errors):
            return failure(400, "INVALID_JSON", "Malformed JSON.")
        if any("if-match" in str(e["loc"]).lower() and e["type"] == "missing" for e in errors):
            return failure(428, "REVISION_REQUIRED", "Supply the draft ETag in If-Match.")
        # Pydantic input, ctx and arbitrary extra field names can contain secrets.
        fields = [
            {
                "path": ".".join(map(str, e["loc"])) if e["type"] != "extra_forbidden" else "body",
                "reason": e["type"],
            }
            for e in errors[:10]
        ]
        return failure(422, "VALIDATION_ERROR", "Invalid request fields.", fields)

    @app.exception_handler(IntegrityError)
    async def conflict(request: Request, exc: IntegrityError) -> JSONResponse:
        return failure(409, "CONFLICT", "A database constraint prevented this change.")

    @app.exception_handler(SQLAlchemyError)
    async def database_error(request: Request, exc: SQLAlchemyError) -> JSONResponse:
        return failure(503, "DATABASE_UNAVAILABLE", "Database unavailable.")


class RequestBoundary:
    """Bound incoming bytes before parsing and log only low-risk metadata."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        request = Request(scope, receive)
        started = time.monotonic()
        supplied = request.headers.get("x-correlation-id", "")
        try:
            cid = UUID(supplied) if len(supplied) == 36 else uuid4()
        except ValueError:
            cid = uuid4()
        token = correlation_id.set(cid)
        status: int | None = None

        async def respond(message: Message) -> None:
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
                message["headers"].extend(
                    [(b"x-correlation-id", str(cid).encode()), (b"cache-control", b"no-store")]
                )
            await send(message)

        body = bytearray()
        delivered = False

        async def replay() -> Message:
            nonlocal delivered
            if delivered:
                return await receive()
            delivered = True
            return {"type": "http.request", "body": bytes(body), "more_body": False}

        try:
            try:
                async with asyncio.timeout(BODY_SECONDS):
                    async for chunk in request.stream():
                        if len(body) + len(chunk) > MAX_BYTES:
                            await failure(413, "BODY_TOO_LARGE", "Request exceeds 256 KiB.")(
                                scope, receive, respond
                            )
                            return
                        body.extend(chunk)
            except TimeoutError:
                await failure(408, "REQUEST_TIMEOUT", "Request body timed out.")(
                    scope, receive, respond
                )
            else:
                await self.app(scope, replay, respond)
        except Exception:
            if status is not None:
                raise
            await failure(500, "INTERNAL_ERROR", "Unexpected server error.")(
                scope, receive, respond
            )
        finally:
            route = getattr(scope.get("route"), "path", "<unmatched>")
            log_request(request.method, route, status or 500, (time.monotonic() - started) * 1000)
            correlation_id.reset(token)
