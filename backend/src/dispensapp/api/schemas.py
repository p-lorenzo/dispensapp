"""Request/response bodies. Kept separate from tables so the API can evolve on its own."""

from datetime import date, datetime
from typing import Annotated, Literal

from pydantic import BaseModel, Field, StringConstraints

from ..models import (
    ImportStatus,
    ItemSource,
    MealSlot,
    Module,
    RecipeKind,
    RecipeStatus,
    RecurringMode,
    SourceType,
)

Password = Annotated[str, Field(min_length=8, max_length=200)]
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=60)]


class LoginIn(BaseModel):
    username: str
    password: str


class HouseholdOut(BaseModel):
    id: int
    name: str
    servings: int
    modules: list[Module]


class HouseholdPatch(BaseModel):
    servings: int = Field(ge=1, le=20)


class ProfilePatch(BaseModel):
    display_name: Name


class PasswordChangeIn(BaseModel):
    current: str
    new: Password


class UserOut(BaseModel):
    id: int
    username: str
    display_name: str
    has_api_token: bool
    is_admin: bool
    household: HouseholdOut


class LinkIn(BaseModel):
    token: str


class LinkAcceptIn(LinkIn):
    password: Password


class LinkPreviewOut(BaseModel):
    username: str
    display_name: str
    household: str
    # False for a password reset.
    is_invite: bool


class LinkOut(BaseModel):
    token: str
    expires_at: datetime


class AccountIn(BaseModel):
    username: Annotated[
        str, StringConstraints(strip_whitespace=True, to_lower=True, pattern=r"^[a-z0-9._-]{2,30}$")
    ]
    display_name: Name


class AccountPatch(BaseModel):
    household_id: int | None = None
    disabled: bool | None = None


class AccountOut(BaseModel):
    id: int
    username: str
    display_name: str
    is_admin: bool
    # Invited, no password chosen yet.
    pending: bool
    disabled: bool
    link_expires_at: datetime | None


class NewAccountOut(BaseModel):
    account: AccountOut
    link: LinkOut


class AdminHouseholdIn(BaseModel):
    name: Name
    servings: int = Field(default=2, ge=1, le=20)


class AdminHouseholdPatch(BaseModel):
    name: Name | None = None
    modules: list[Module] | None = None
    disabled: bool | None = None


class AdminHouseholdOut(HouseholdOut):
    disabled: bool
    created_at: datetime
    recipes: int
    products: int
    weeks: int
    members: list[AccountOut]


class CopyRecipesIn(BaseModel):
    source_id: int
    # All reviewed recipes when missing.
    recipe_ids: list[int] | None = None


class CopyRecipesOut(BaseModel):
    copied: int
    # Already there, by link or title.
    skipped: int


class TokenOut(BaseModel):
    token: str


class ProductOut(BaseModel):
    id: int
    name: str
    label: str
    aisle: str | None
    is_pantry_staple: bool


class ProductPatch(BaseModel):
    label: str | None = None
    aisle: str | None = None
    is_pantry_staple: bool | None = None


class ProductMergeIn(BaseModel):
    target_id: int


class IngredientIn(BaseModel):
    name: str = Field(min_length=1, description="Product name, e.g. 'ceci'")
    qty: float | None = Field(default=None, ge=0)
    unit: str | None = None
    note: str | None = None
    raw_text: str | None = None
    aisle: str | None = Field(default=None, description="Supermarket aisle hint for new products")


class RecipeIn(BaseModel):
    title: str = Field(min_length=1)
    kind: RecipeKind = RecipeKind.human
    source_type: SourceType = SourceType.manual
    source_url: str | None = None
    servings: int | None = Field(default=None, ge=1)
    prep_minutes: int | None = Field(default=None, ge=0)
    steps_md: str = ""
    notes: str = ""
    tags: list[str] = []
    status: RecipeStatus = RecipeStatus.ready
    is_side: bool = Field(default=False, description="Side dish: planned apart, not counted as a meal")
    ingredients: list[IngredientIn] = []
    image_url: str | None = Field(
        default=None, description="Remote image downloaded and stored by the server"
    )


class ImportIn(BaseModel):
    url: str = Field(min_length=1, max_length=4000, description="Link, or share text containing one")
    text: str | None = Field(default=None, max_length=20000, description="Pasted caption or recipe text")


class ImportRetryIn(BaseModel):
    text: str | None = Field(default=None, max_length=20000)


class ImportOut(BaseModel):
    id: int
    url: str
    status: ImportStatus
    error: str | None
    recipe_id: int | None
    recipe_title: str | None
    created_at: datetime


class ImportClaimOut(BaseModel):
    """Everything the worker needs, so it never has to read the catalog."""

    id: int
    attempt: int
    url: str
    text: str | None
    aisles: list[str]
    tags: list[str]
    # Existing product names, so the same thing is not added under a second name.
    products: list[str]


class ImportCompleteIn(BaseModel):
    attempt: int
    recipe: RecipeIn
    image_base64: str | None = None
    image_type: str | None = None


class ImportFailIn(BaseModel):
    attempt: int
    error: str = Field(min_length=1, max_length=500)


class IngredientOut(BaseModel):
    product_id: int
    name: str
    aisle: str | None
    is_pantry_staple: bool
    qty: float | None
    unit: str | None
    note: str | None
    raw_text: str | None
    display_qty: str


class RecipeSummary(BaseModel):
    id: int
    kind: RecipeKind
    title: str
    source_type: SourceType
    source_url: str | None
    image_url: str | None
    prep_minutes: int | None
    servings: int | None
    tags: list[str]
    status: RecipeStatus
    is_side: bool
    last_planned: date | None


class RecipeOut(RecipeSummary):
    steps_md: str
    notes: str
    ingredients: list[IngredientOut]
    created_at: datetime
    updated_at: datetime


class PlanEntryIn(BaseModel):
    recipe_id: int
    servings: int | None = Field(default=None, ge=1)


class PlanEntryPatch(BaseModel):
    servings: int | None = Field(default=None, ge=1)
    cooked_units: int | None = Field(
        default=None, ge=0, description="Plan units prepared so far (days for pets, meals for humans)"
    )
    # Shortcut for all units prepared (true) or none (false).
    cooked: bool | None = None


class PlanEntryOut(BaseModel):
    recipe: RecipeSummary
    servings: int
    # Plan units: days for pet recipes, household meals for human ones.
    units: int
    cooked_units: int
    cooked: bool
    added_by: str | None


class WeekOut(BaseModel):
    id: int
    week_start: date
    closed_at: datetime | None = None
    is_active: bool
    entries: list[PlanEntryOut]
    open_items: int
    # Plan servings are always a multiple of this (everyone at home eats every meal).
    household_servings: int


class WeekBrief(BaseModel):
    id: int
    week_start: date
    closed_at: datetime | None = None
    recipes: int


class RecipeRef(BaseModel):
    id: int
    title: str
    kind: RecipeKind = RecipeKind.human


class ShoppingItemOut(BaseModel):
    id: int
    product_id: int
    label: str
    aisle: str | None
    qty: float | None
    unit: str | None
    display_qty: str
    source: ItemSource
    for_pets: bool
    recipes: list[RecipeRef]
    checked: bool
    checked_by: str | None
    updated_at: datetime


class ShoppingSection(BaseModel):
    aisle: str
    items: list[ShoppingItemOut]


class SuggestionOut(BaseModel):
    recurring_id: int
    product_id: int
    label: str
    display_qty: str


class PantryCheckOut(BaseModel):
    product_id: int
    label: str
    recipes: list[RecipeRef]


class ShoppingOut(BaseModel):
    week_id: int
    week_start: date
    closed_at: datetime | None = None
    sections: list[ShoppingSection]
    suggestions: list[SuggestionOut]
    pantry_check: list[PantryCheckOut]


class ItemIn(BaseModel):
    """Either free text ("2 latte", "500 g farina") or explicit fields."""

    text: str | None = None
    name: str | None = None
    qty: float | None = Field(default=None, ge=0)
    unit: str | None = None


class ItemPatch(BaseModel):
    checked: bool | None = None
    # Client timestamp of the change, for last-write-wins replays from offline queues.
    at: datetime | None = None
    qty: float | None = Field(default=None, ge=0)
    unit: str | None = None


class RecurringIn(BaseModel):
    name: str = Field(min_length=1)
    qty: float | None = Field(default=None, ge=0)
    unit: str | None = None
    mode: RecurringMode = RecurringMode.auto
    aisle: str | None = None


class RecurringPatch(BaseModel):
    qty: float | None = Field(default=None, ge=0)
    unit: str | None = None
    mode: RecurringMode | None = None


class RecurringOut(BaseModel):
    id: int
    product_id: int
    label: str
    aisle: str | None
    qty: float | None
    unit: str | None
    display_qty: str
    mode: RecurringMode


class DinderCardOut(BaseModel):
    recipe: RecipeSummary
    servings: int
    units: int
    cooked_units: int
    cooked: bool
    ingredients: list[str]


class DinderSlotOut(BaseModel):
    meal_slot: MealSlot
    total_mains: int
    total_sides: int
    voted_count: int
    total_count: int
    can_undo: bool
    my_completed: bool
    results_ready: bool
    household_ready: bool
    waiting_for: list[str]
    current_round: Literal["mains", "sides"] | None
    remaining_mains: list[DinderCardOut]
    remaining_sides: list[DinderCardOut]
    # Hidden (None) until every household member has finished swiping this slot.
    matched_mains: list[DinderCardOut] | None = None
    matched_sides: list[DinderCardOut] | None = None


class DinderTodayOut(BaseModel):
    week_id: int
    day: date
    household_ready: bool
    members: list[str]
    lunch: DinderSlotOut
    dinner: DinderSlotOut


class DinderVoteIn(BaseModel):
    recipe_id: int
    liked: bool


class DinderResetIn(BaseModel):
    scope: Literal["me", "all"] = "all"
