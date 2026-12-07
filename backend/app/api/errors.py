"""Error JSON shared by every endpoint."""

from __future__ import annotations

from fastapi import Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse


class ApiError(Exception):
    def __init__(self, status_code: int, code: str, message: str) -> None:
        self.status_code = status_code
        self.code = code
        self.message = message
        super().__init__(message)


def error_body(code: str, message: str) -> dict[str, dict[str, str]]:
    return {"error": {"code": code, "message": message}}


async def api_error(_request: Request, exc: ApiError) -> JSONResponse:
    return JSONResponse(status_code=exc.status_code, content=error_body(exc.code, exc.message))


async def validation_error(_request: Request, exc: RequestValidationError) -> JSONResponse:
    parts: list[str] = []
    for item in exc.errors():
        location = [str(piece) for piece in item.get("loc", ()) if piece != "body"]
        message = str(item.get("msg", "invalid"))
        parts.append(f"{'.'.join(location)}: {message}" if location else message)
    return JSONResponse(
        status_code=422,
        content=error_body("validation_error", "; ".join(parts) or "Invalid request."),
    )
