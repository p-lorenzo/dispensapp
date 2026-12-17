"""Products and recipes."""

import mimetypes
import uuid
from dataclasses import dataclass
from pathlib import Path

import httpx
from sqlmodel import Session, col, func, select

from ..config import get_settings
from ..models import (
    Product,
    Recipe,
    RecipeIngredient,
    RecipeKind,
    RecipeStatus,
    SourceType,
    WeekPlan,
    WeekPlanRecipe,
    utcnow,
)
from ..units import DEFAULT_PANTRY, italian_name_variants, normalize_name

# Display order of supermarket aisles; unknown aisles sort after these.
DEFAULT_AISLES = [
    "Frutta e verdura",
    "Pane e forno",
    "Carne e pesce",
    "Latticini e uova",
    "Gastronomia e frigo",
    "Pasta, riso e cereali",
    "Legumi e conserve",
    "Spezie, condimenti e salse",
    "Colazione e snack",
    "Surgelati",
    "Bevande",
    "Casa e igiene",
    "Animali",
    "Altro",
]

MAX_IMAGE_BYTES = 10 * 1024 * 1024


def aisle_sort_key(aisle: str | None) -> tuple[int, str]:
    if aisle is None:
        return (len(DEFAULT_AISLES) + 1, "")
    try:
        return (DEFAULT_AISLES.index(aisle), aisle)
    except ValueError:
        return (len(DEFAULT_AISLES), aisle.lower())


def get_or_create_product(session: Session, name: str, aisle: str | None = None) -> Product:
    key = normalize_name(name)
    if not key:
        raise ValueError("empty product name")
    product = session.exec(select(Product).where(Product.name == key)).first()
    if product is None:
        # Avoid creating singular/plural duplicates (e.g. "cipolle" when "cipolla" exists).
        variants = [v for v in italian_name_variants(key) if v != key]
        if variants:
            product = session.exec(
                select(Product).where(col(Product.name).in_(variants)).order_by(col(Product.id))
            ).first()
    if product is None:
        product = Product(
            name=key,
            label=name.strip()[:1].upper() + name.strip()[1:],
            aisle=aisle,
            is_pantry_staple=key in DEFAULT_PANTRY,
        )
        session.add(product)
        session.flush()
    elif aisle and not product.aisle:
        # First source that knows the aisle wins; humans can still edit it.
        product.aisle = aisle
    return product


@dataclass
class IngredientData:
    name: str
    qty: float | None = None
    unit: str | None = None
    note: str | None = None
    raw_text: str | None = None
    aisle: str | None = None


@dataclass
class RecipeData:
    title: str
    kind: RecipeKind = RecipeKind.human
    source_type: SourceType = SourceType.manual
    source_url: str | None = None
    servings: int | None = None
    prep_minutes: int | None = None
    steps_md: str = ""
    notes: str = ""
    tags: list[str] | None = None
    status: RecipeStatus = RecipeStatus.ready
    is_side: bool = False
    ingredients: list[IngredientData] | None = None


def find_recipe_by_url(session: Session, url: str) -> Recipe | None:
    return session.exec(select(Recipe).where(Recipe.source_url == url)).first()


def apply_recipe(session: Session, recipe: Recipe, data: RecipeData) -> Recipe:
    """Overwrite a recipe's fields and replace its ingredient list."""
    recipe.kind = data.kind
    recipe.title = data.title.strip()
    recipe.source_type = data.source_type
    recipe.source_url = data.source_url or None
    recipe.servings = data.servings
    recipe.prep_minutes = data.prep_minutes
    recipe.steps_md = data.steps_md
    recipe.notes = data.notes
    recipe.tags = sorted({t.strip().lower() for t in (data.tags or []) if t.strip()})
    recipe.status = data.status
    recipe.is_side = data.is_side
    recipe.updated_at = utcnow()
    session.add(recipe)
    session.flush()

    for old in session.exec(select(RecipeIngredient).where(RecipeIngredient.recipe_id == recipe.id)):
        session.delete(old)
    for position, ing in enumerate(data.ingredients or []):
        product = get_or_create_product(session, ing.name, ing.aisle)
        session.add(
            RecipeIngredient(
                recipe_id=recipe.id,
                position=position,
                product_id=product.id,
                qty=ing.qty,
                unit=ing.unit or None,
                note=ing.note or None,
                raw_text=ing.raw_text or None,
            )
        )
    session.flush()
    return recipe


def recipe_ingredients(session: Session, recipe_id: int) -> list[tuple[RecipeIngredient, Product]]:
    stmt = (
        select(RecipeIngredient, Product)
        .join(Product, col(Product.id) == RecipeIngredient.product_id)
        .where(RecipeIngredient.recipe_id == recipe_id)
        .order_by(col(RecipeIngredient.position))
    )
    return list(session.exec(stmt).all())


def last_planned_subquery():
    return (
        select(WeekPlanRecipe.recipe_id, func.max(WeekPlan.week_start).label("last_planned"))
        .join(WeekPlan, col(WeekPlan.id) == WeekPlanRecipe.week_plan_id)
        .group_by(col(WeekPlanRecipe.recipe_id))
        .subquery()
    )


def all_tags(session: Session, kind: RecipeKind | None = None) -> list[str]:
    stmt = select(Recipe.tags)
    if kind is not None:
        stmt = stmt.where(Recipe.kind == kind)
    tags: set[str] = set()
    for recipe_tags in session.exec(stmt):
        tags.update(recipe_tags)
    return sorted(tags)


def recipe_product_names(session: Session, kind: RecipeKind) -> list[str]:
    """Products used by recipes of this kind, most used first."""
    stmt = (
        select(Product.name)
        .join(RecipeIngredient, col(RecipeIngredient.product_id) == Product.id)
        .join(Recipe, col(Recipe.id) == RecipeIngredient.recipe_id)
        .where(Recipe.kind == kind)
        .group_by(col(Product.id))
        .order_by(func.count().desc(), col(Product.name))
    )
    return list(session.exec(stmt).all())


# --- images -----------------------------------------------------------------


def _image_ext(content_type: str | None, fallback_name: str = "") -> str:
    if content_type:
        ext = mimetypes.guess_extension(content_type.split(";")[0].strip())
        if ext in {".jpg", ".jpeg", ".png", ".webp", ".gif", ".avif"}:
            return ".jpg" if ext == ".jpeg" else ext
    suffix = Path(fallback_name).suffix.lower()
    return suffix if suffix in {".jpg", ".jpeg", ".png", ".webp", ".gif", ".avif"} else ".jpg"


def store_image(data: bytes, content_type: str | None, filename: str = "") -> str:
    if len(data) > MAX_IMAGE_BYTES:
        raise ValueError("image too large")
    if content_type and not content_type.startswith("image/"):
        raise ValueError("not an image")
    images = get_settings().images_dir
    images.mkdir(parents=True, exist_ok=True)
    name = f"{uuid.uuid4().hex}{_image_ext(content_type, filename)}"
    (images / name).write_bytes(data)
    return name


def fetch_image(url: str) -> str:
    """Download a remote image (recipe pages, video thumbnails) into the data dir."""
    headers = {"User-Agent": "Mozilla/5.0 (dispensapp image fetcher)"}
    with (
        httpx.Client(timeout=15, follow_redirects=True, headers=headers) as client,
        client.stream("GET", url) as resp,
    ):
        resp.raise_for_status()
        chunks, size = [], 0
        for chunk in resp.iter_bytes():
            size += len(chunk)
            if size > MAX_IMAGE_BYTES:
                raise ValueError("image too large")
            chunks.append(chunk)
        return store_image(b"".join(chunks), resp.headers.get("content-type"), url)


def delete_image(name: str | None) -> None:
    if name:
        (get_settings().images_dir / name).unlink(missing_ok=True)
