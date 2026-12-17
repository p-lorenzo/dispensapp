"""Import a recipe from a link: user-facing queue plus the endpoints of the importer worker."""

import base64
import binascii
import hmac
import logging

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from fastapi.responses import JSONResponse
from sqlmodel import col, select

from ..config import get_settings
from ..events import publish
from ..models import Household, ImportJob, ImportStatus, Module, Recipe, RecipeKind, RecipeStatus, utcnow
from ..services import catalog, imports
from ..tenancy import enter_all_households, enter_household
from .deps import CurrentUser, DbSession, require_module
from .recipes import recipe_data
from .schemas import ImportClaimOut, ImportCompleteIn, ImportFailIn, ImportIn, ImportOut, ImportRetryIn

router = APIRouter(prefix="/api/imports", tags=["imports"])

# The worker polls every few seconds: keep that out of the access log.
logging.getLogger("uvicorn.access").addFilter(lambda record: "/api/imports/claim" not in record.getMessage())


# For the endpoints used by people: links already queued are still processed when the module is off.
user_endpoint = [Depends(require_module(Module.imports))]


def require_worker(request: Request, session: DbSession) -> None:
    """The worker has its own secret: it can drain the queue of every household but not act as a user."""
    expected = get_settings().importer_token
    given = request.headers.get("authorization", "")
    if not expected or not hmac.compare_digest(given.encode(), f"Bearer {expected}".encode()):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "invalid importer token")
    enter_all_households(session)


def _out(job: ImportJob, title: str | None) -> ImportOut:
    return ImportOut(
        id=job.id,
        url=job.url,
        status=job.status,
        error=job.error,
        recipe_id=job.recipe_id,
        recipe_title=title,
        created_at=job.created_at,
    )


def _get(session: DbSession, job_id: int) -> ImportJob:
    job = session.get(ImportJob, job_id)
    if job is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "import not found")
    return job


def _leased(session: DbSession, job_id: int, attempt: int) -> ImportJob:
    """The job the worker is reporting on. From here on only its household is visible."""
    job = _get(session, job_id)
    if job.status != ImportStatus.running or job.attempts != attempt:
        raise HTTPException(status.HTTP_409_CONFLICT, "import lease lost")
    enter_household(session, session.get(Household, job.household_id))
    return job


@router.get("", dependencies=user_endpoint)
def list_imports(session: DbSession, _user: CurrentUser) -> list[ImportOut]:
    rows = session.exec(
        select(ImportJob, Recipe.title)
        .outerjoin(Recipe, col(Recipe.id) == ImportJob.recipe_id)
        .order_by(col(ImportJob.id).desc())
        .limit(20)
    )
    return [_out(job, title) for job, title in rows]


@router.post(
    "", status_code=status.HTTP_202_ACCEPTED, dependencies=user_endpoint, responses={409: {}, 503: {}}
)
def create_import(body: ImportIn, session: DbSession, user: CurrentUser):
    if not get_settings().importer_token:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "link import is not configured")
    try:
        url = imports.normalize_url(body.url)
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "invalid link") from exc
    if existing := catalog.find_recipe_by_url(session, url):
        return JSONResponse(
            {"detail": "recipe with this source_url already exists", "id": existing.id},
            status_code=status.HTTP_409_CONFLICT,
        )
    if job := imports.find_open(session, url):
        return _out(job, None)
    job = ImportJob(url=url, text=(body.text or "").strip() or None, created_by_id=user.id)
    session.add(job)
    session.commit()
    publish(session, "imports")
    return _out(job, None)


@router.post("/{job_id}/retry", dependencies=user_endpoint)
def retry_import(job_id: int, body: ImportRetryIn, session: DbSession, _user: CurrentUser) -> ImportOut:
    job = _get(session, job_id)
    if job.status != ImportStatus.failed:
        raise HTTPException(status.HTTP_409_CONFLICT, "only failed imports can be retried")
    job.status, job.error, job.attempts, job.updated_at = ImportStatus.queued, None, 0, utcnow()
    if text := (body.text or "").strip():
        job.text = text
    session.add(job)
    session.commit()
    publish(session, "imports")
    return _out(job, None)


@router.delete("/{job_id}", status_code=status.HTTP_204_NO_CONTENT, dependencies=user_endpoint)
def delete_import(job_id: int, session: DbSession, _user: CurrentUser) -> None:
    """Drop the queue entry only; an imported recipe stays in the catalog."""
    session.delete(_get(session, job_id))
    session.commit()
    publish(session, "imports")


# --- worker -----------------------------------------------------------------


@router.post("/claim", dependencies=[Depends(require_worker)], responses={204: {}})
def claim_import(session: DbSession, recover: bool = False) -> ImportClaimOut | None:
    """Next job, or 204. No long polling: a claim must never outlive the worker that asked for it."""
    job = imports.claim_next(session, recover)
    if job is None:
        return Response(status_code=status.HTTP_204_NO_CONTENT)
    enter_household(session, session.get(Household, job.household_id))
    publish(session, "imports")
    return ImportClaimOut(
        id=job.id,
        attempt=job.attempts,
        url=job.url,
        text=job.text,
        aisles=catalog.DEFAULT_AISLES,
        tags=catalog.all_tags(session, kind=RecipeKind.human),
        products=catalog.recipe_product_names(session, RecipeKind.human)[:400],
    )


@router.post("/{job_id}/complete", dependencies=[Depends(require_worker)])
def complete_import(job_id: int, body: ImportCompleteIn, session: DbSession) -> ImportOut:
    job = _leased(session, job_id, body.attempt)
    recipe = catalog.find_recipe_by_url(session, job.url)
    if recipe is None:
        # Imported content is untrusted: always a draft, always tied to the requested link.
        data = recipe_data(body.recipe)
        data.status, data.source_url = RecipeStatus.draft, job.url
        recipe = Recipe(title=data.title, created_by_id=job.created_by_id)
        catalog.apply_recipe(session, recipe, data)
        if body.image_base64:
            try:
                image = base64.b64decode(body.image_base64, validate=True)
                recipe.image_path = catalog.store_image(image, body.image_type)
            except (ValueError, binascii.Error):
                pass  # a missing photo must not block the import
    job.status, job.recipe_id, job.error, job.updated_at = ImportStatus.done, recipe.id, None, utcnow()
    session.add(job)
    session.commit()
    publish(session, "recipes")
    publish(session, "products")
    publish(session, "imports")
    return _out(job, recipe.title)


@router.post("/{job_id}/fail", dependencies=[Depends(require_worker)])
def fail_import(job_id: int, body: ImportFailIn, session: DbSession) -> ImportOut:
    job = _leased(session, job_id, body.attempt)
    job.status, job.error, job.updated_at = ImportStatus.failed, body.error, utcnow()
    session.add(job)
    session.commit()
    publish(session, "imports")
    return _out(job, None)
