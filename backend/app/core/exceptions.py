from collections.abc import Mapping
from http import HTTPStatus

from fastapi import Request
from fastapi.exceptions import RequestValidationError
from starlette.exceptions import HTTPException
from starlette.responses import JSONResponse

from app.core.logging import logger


def error_response(
    request: Request,
    status: int,
    code: str,
    message: str,
    headers: Mapping[str, str] | None = None,
) -> JSONResponse:
    return JSONResponse(
        status_code=status,
        headers={"Cache-Control": "no-store", **(headers or {})},
        content={
            "error": {
                "code": code,
                "message": message,
                "request_id": request.state.request_id,
            }
        },
    )


async def http_error(request: Request, exc: HTTPException) -> JSONResponse:
    try:
        status = HTTPStatus(exc.status_code)
        return error_response(
            request, status, status.name.lower(), status.phrase, headers=exc.headers
        )
    except ValueError:
        return error_response(request, exc.status_code, "http_error", "Request failed")


async def validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
    return error_response(request, 422, "validation_error", "Request validation failed")


async def unexpected_error(request: Request, exc: Exception) -> JSONResponse:
    logger.error(
        "request_failed",
        extra={"request_id": request.state.request_id, "error_type": type(exc).__name__},
    )
    return error_response(request, 500, "internal_error", "Internal server error")
