"""Database tables.

Every shopping-list row points at a Product, so recipe ingredients, recurring
items and manual additions share one vocabulary (name, aisle, pantry flag) and
can be merged and grouped consistently.
"""

from datetime import UTC, date, datetime
from enum import StrEnum

from sqlalchemy import JSON, Column, UniqueConstraint
from sqlmodel import Field, SQLModel


def utcnow() -> datetime:
    return datetime.now(UTC)


class SourceType(StrEnum):
    tiktok = "tiktok"
    instagram = "instagram"
    youtube = "youtube"
    web = "web"
    manual = "manual"


class RecipeStatus(StrEnum):
    # Imported by an agent, waiting for a human check before it shows in the catalog.
    draft = "draft"
    ready = "ready"


class RecipeKind(StrEnum):
    human = "human"
    pet = "pet"


class ItemSource(StrEnum):
    recipe = "recipe"
    recurring = "recurring"
    manual = "manual"


class RecurringMode(StrEnum):
    # Added to every new week's list automatically.
    auto = "auto"
    # Offered as a one-tap suggestion on the list.
    suggest = "suggest"


class MealSlot(StrEnum):
    lunch = "lunch"
    dinner = "dinner"


class ImportStatus(StrEnum):
    queued = "queued"
    running = "running"
    done = "done"
    failed = "failed"


class Module(StrEnum):
    """Optional features, switched on per household by the admin."""

    pets = "pets"
    dinder = "dinder"
    imports = "imports"


class Household(SQLModel, table=True):
    """A family: owns its catalog, weeks and lists. Nothing is shared between households."""

    id: int | None = Field(default=None, primary_key=True)
    name: str
    # Servings of a meal at home; recipes are scaled to this by default.
    servings: int = 2
    modules: list[str] = Field(
        default_factory=lambda: [Module.imports.value], sa_column=Column(JSON, nullable=False)
    )
    # Members of a disabled household cannot sign in; its data is kept.
    disabled_at: datetime | None = None
    created_at: datetime = Field(default_factory=utcnow)


class User(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    household_id: int = Field(foreign_key="household.id", index=True)
    # Manages households and accounts. Gives no access to the data of other households.
    is_admin: bool = False
    username: str = Field(unique=True, index=True)
    display_name: str
    # Empty until the invited person chooses a password.
    password_hash: str = ""
    # sha256 of the personal API token (iOS Shortcut, import agents).
    api_token_hash: str | None = Field(default=None, index=True)
    disabled_at: datetime | None = None
    created_at: datetime = Field(default_factory=utcnow)


class AuthSession(SQLModel, table=True):
    # sha256 of the cookie value; the raw token is never stored.
    id: str = Field(primary_key=True)
    user_id: int = Field(foreign_key="user.id", index=True)
    expires_at: datetime


class AccessLink(SQLModel, table=True):
    """Single-use link to choose a password: an invitation or a reset. One per account."""

    # sha256 of the token in the link; the raw token is never stored.
    id: str = Field(primary_key=True)
    user_id: int = Field(foreign_key="user.id", unique=True)
    expires_at: datetime


class Product(SQLModel, table=True):
    __table_args__ = (UniqueConstraint("household_id", "name", name="uq_product_household_name"),)

    id: int | None = Field(default=None, primary_key=True)
    # On tables with household_id, tenancy.py fills it in when the row is saved.
    household_id: int = Field(default=None, foreign_key="household.id", index=True)
    # Lowercased, whitespace-collapsed; the identity used for merging.
    name: str = Field(index=True)
    label: str
    aisle: str | None = None
    # Always at home (salt, oil): left out of generated lists, shown as "check pantry".
    is_pantry_staple: bool = False
    created_at: datetime = Field(default_factory=utcnow)


class Recipe(SQLModel, table=True):
    __table_args__ = (UniqueConstraint("household_id", "source_url", name="uq_recipe_household_source_url"),)

    id: int | None = Field(default=None, primary_key=True)
    household_id: int = Field(default=None, foreign_key="household.id", index=True)
    kind: RecipeKind = Field(default=RecipeKind.human, index=True)
    title: str
    source_type: SourceType = SourceType.manual
    source_url: str | None = None
    image_path: str | None = None
    servings: int | None = None
    prep_minutes: int | None = None
    steps_md: str = ""
    notes: str = ""
    tags: list[str] = Field(default_factory=list, sa_column=Column(JSON, nullable=False))
    status: RecipeStatus = RecipeStatus.ready
    # Side dish (contorno): planned in its own section, not counted as a meal.
    is_side: bool = False
    created_by_id: int | None = Field(default=None, foreign_key="user.id")
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)


class RecipeIngredient(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    recipe_id: int = Field(foreign_key="recipe.id", index=True)
    position: int = 0
    product_id: int = Field(foreign_key="product.id", index=True)
    qty: float | None = None
    unit: str | None = None
    note: str | None = None
    # Original text as found in the source, kept for review and re-parsing.
    raw_text: str | None = None


class ImportJob(SQLModel, table=True):
    """A link waiting to be turned into a draft recipe by the external importer."""

    id: int | None = Field(default=None, primary_key=True)
    household_id: int = Field(default=None, foreign_key="household.id", index=True)
    url: str = Field(index=True)
    # Caption or recipe text pasted by the user, for sources the importer cannot read.
    text: str | None = None
    status: ImportStatus = Field(default=ImportStatus.queued, index=True)
    # Bumped on every claim, so a worker that lost its lease cannot report a stale result.
    attempts: int = 0
    error: str | None = None
    recipe_id: int | None = Field(default=None, foreign_key="recipe.id", ondelete="SET NULL")
    created_by_id: int | None = Field(default=None, foreign_key="user.id")
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)


class WeekPlan(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    household_id: int = Field(default=None, foreign_key="household.id", index=True)
    # Date the cycle was opened.
    week_start: date = Field(index=True)
    # NULL means this is the household's active cycle; set when closed manually.
    closed_at: datetime | None = Field(default=None, index=True)
    created_at: datetime = Field(default_factory=utcnow)


class WeekPlanRecipe(SQLModel, table=True):
    __table_args__ = (UniqueConstraint("week_plan_id", "recipe_id"),)

    id: int | None = Field(default=None, primary_key=True)
    week_plan_id: int = Field(foreign_key="weekplan.id", index=True)
    recipe_id: int = Field(foreign_key="recipe.id", index=True)
    servings: int
    # Plan units already prepared: days for pet recipes, household meals for human ones.
    cooked_units: int = 0
    # True once every planned unit is prepared (kept in sync with cooked_units).
    cooked: bool = False
    added_by_id: int | None = Field(default=None, foreign_key="user.id")
    added_at: datetime = Field(default_factory=utcnow)


class RecurringItem(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    product_id: int = Field(foreign_key="product.id", unique=True)
    qty: float | None = None
    unit: str | None = None
    mode: RecurringMode = RecurringMode.auto


class ShoppingItem(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    week_plan_id: int = Field(foreign_key="weekplan.id", index=True)
    product_id: int = Field(foreign_key="product.id", index=True)
    qty: float | None = None
    unit: str | None = None
    # Incompatible unit buckets for one product (e.g. [{"qty": 4, "unit": None}, {"qty": 30, "unit": "g"}]).
    amounts: list[dict[str, float | str | None]] = Field(
        default_factory=list, sa_column=Column(JSON, nullable=False)
    )
    source: ItemSource
    # Separates pet-recipe rows from human-recipe rows even for the same product.
    for_pets: bool = False
    recipe_ids: list[int] = Field(default_factory=list, sa_column=Column(JSON, nullable=False))
    checked: bool = False
    checked_by_id: int | None = Field(default=None, foreign_key="user.id")
    # Last-write-wins clock for offline check/uncheck replays.
    updated_at: datetime = Field(default_factory=utcnow)
    created_at: datetime = Field(default_factory=utcnow)


class DinderSession(SQLModel, table=True):
    __table_args__ = (UniqueConstraint("week_plan_id", "day", "meal_slot", "user_id"),)

    id: int | None = Field(default=None, primary_key=True)
    week_plan_id: int = Field(foreign_key="weekplan.id", index=True)
    day: date = Field(index=True)
    meal_slot: MealSlot
    user_id: int = Field(foreign_key="user.id", index=True)
    completed_at: datetime | None = Field(default=None)
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)


class DinderVote(SQLModel, table=True):
    __table_args__ = (UniqueConstraint("session_id", "recipe_id"),)

    id: int | None = Field(default=None, primary_key=True)
    session_id: int = Field(foreign_key="dindersession.id", index=True)
    recipe_id: int = Field(foreign_key="recipe.id", index=True)
    liked: bool
    voted_at: datetime = Field(default_factory=utcnow)
