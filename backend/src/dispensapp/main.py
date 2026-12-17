"""ASGI entrypoint: API routers plus the built PWA as a single-page app."""

from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse

from .api import admin, auth, dinder, events, household, imports, planning, products, recipes
from .config import get_settings
from .db import migrate
from .throttle import LoginThrottle


@asynccontextmanager
async def lifespan(_app: FastAPI):
    migrate()
    yield


def create_app(run_migrations: bool = True) -> FastAPI:
    docs = get_settings().api_docs
    app = FastAPI(
        title="dispensapp",
        lifespan=lifespan if run_migrations else None,
        docs_url="/docs" if docs else None,
        redoc_url=None,
        openapi_url="/openapi.json" if docs else None,
    )
    app.state.login_throttle = LoginThrottle()
    for module in (auth, household, recipes, imports, products, planning, events, dinder, admin):
        app.include_router(module.router)

    @app.get("/api/health", include_in_schema=False)
    def health() -> dict[str, str]:
        return {"status": "ok"}

    static = get_settings().static_dir
    if static and static.is_dir():
        _mount_spa(app, static)
    return app


def _mount_spa(app: FastAPI, root: Path) -> None:
    index = root / "index.html"

    @app.get("/{path:path}", include_in_schema=False)
    def spa(path: str) -> FileResponse:
        if path.startswith("api/"):
            raise HTTPException(404)
        candidate = (root / path).resolve()
        if path and candidate.is_file() and candidate.is_relative_to(root):
            # Hashed build assets are immutable; the shell and service worker must revalidate.
            immutable = "/_app/immutable/" in f"/{path}"
            cache = "public, max-age=31536000, immutable" if immutable else "no-cache"
            return FileResponse(candidate, headers={"Cache-Control": cache})
        return FileResponse(index, headers={"Cache-Control": "no-cache"})


app = create_app()
