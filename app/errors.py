"""Problem+JSON error envelope shared by every route."""

from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException


class ProblemError(Exception):
    def __init__(
        self,
        status_code: int,
        code: str,
        title: str,
        detail: str = "",
        context: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(detail or title)
        self.status_code = status_code
        self.code = code
        self.title = title
        self.detail = detail
        self.context = context or {}


def problem_body(
    status_code: int, code: str, title: str, detail: str, context: dict[str, Any] | None = None
) -> dict[str, Any]:
    body: dict[str, Any] = {
        "type": "urn:calibration:problem:" + code,
        "title": title,
        "status": status_code,
        "code": code,
        "detail": detail,
    }
    if context:
        body["context"] = context
    return body


def problem_response(
    status_code: int, code: str, title: str, detail: str, context: dict[str, Any] | None = None
) -> JSONResponse:
    return JSONResponse(
        status_code=status_code,
        content=problem_body(status_code, code, title, detail, context),
        media_type="application/problem+json",
    )


def register_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(ProblemError)
    async def _handle_problem(request: Request, exc: ProblemError) -> JSONResponse:
        return problem_response(exc.status_code, exc.code, exc.title, exc.detail, exc.context)

    @app.exception_handler(RequestValidationError)
    async def _handle_validation(request: Request, exc: RequestValidationError) -> JSONResponse:
        raw = exc.errors()
        errors = [
            {
                "field": ".".join(str(part) for part in item.get("loc", ())),
                "message": item.get("msg", ""),
                "type": item.get("type", ""),
            }
            for item in raw
        ]
        return problem_response(
            422,
            "validation_error",
            "请求参数不合法",
            "one or more fields failed validation",
            {"errors": errors},
        )

    @app.exception_handler(StarletteHTTPException)
    async def _handle_http(request: Request, exc: StarletteHTTPException) -> JSONResponse:
        code = {
            401: "unauthenticated",
            403: "permission_denied",
            404: "route_not_found",
            405: "method_not_allowed",
        }.get(exc.status_code, "http_error")
        detail = exc.detail if isinstance(exc.detail, str) else "request failed"
        return problem_response(exc.status_code, code, detail, detail)