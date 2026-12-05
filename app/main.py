"""Application factory for the calibration weight version service."""

from fastapi import FastAPI

from app import __version__
from app.api.weight_versions import router as weight_version_router
from app.errors import register_error_handlers


def create_app() -> FastAPI:
    app = FastAPI(
        title="Calibration Weight Version API",
        version=__version__,
        description=(
            "Weight version lifecycle for the member-space platform: create from a "
            "calibration run, shadow, submit, approve, activate and roll back."
        ),
    )
    register_error_handlers(app)
    app.include_router(weight_version_router)

    @app.get("/healthz", tags=["ops"])
    def healthz() -> dict[str, str]:
        return {"status": "ok", "service": "calibration-weight-versions", "version": __version__}

    return app


app = create_app()
