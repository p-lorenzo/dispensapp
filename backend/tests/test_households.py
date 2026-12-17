"""Nothing of one household may be visible to, or changed by, another one."""

import base64
import io
import sqlite3

import pytest
from conftest import make_recipe
from sqlmodel import Session, select

from dispensapp import tenancy
from dispensapp.models import Household, Product, Recipe

URL = "https://example.com/hummus"
PNG = {"file": ("a.png", io.BytesIO(b"img"), "image/png")}

# Every endpoint that takes the id of something owned by a household.
BY_ID = {
    ("GET", "/api/recipes/{recipe_id}"): None,
    ("PUT", "/api/recipes/{recipe_id}"): {"title": "Rubata"},
    ("DELETE", "/api/recipes/{recipe_id}"): None,
    ("POST", "/api/recipes/{recipe_id}/image"): PNG,
    ("GET", "/api/images/{name}"): None,
    ("PATCH", "/api/products/{product_id}"): {"is_pantry_staple": True},
    ("POST", "/api/products/{product_id}/merge"): {"target_id": "{own_product_id}"},
    ("GET", "/api/weeks/{week_id}"): None,
    ("POST", "/api/weeks/{week_id}/recipes"): {"recipe_id": "{own_recipe_id}"},
    ("PATCH", "/api/weeks/{week_id}/recipes/{recipe_id}"): {"cooked": True},
    ("DELETE", "/api/weeks/{week_id}/recipes/{recipe_id}"): None,
    ("GET", "/api/weeks/{week_id}/shopping"): None,
    ("POST", "/api/weeks/{week_id}/shopping/items"): {"text": "2 latte"},
    ("POST", "/api/weeks/{week_id}/shopping/suggestions/{recurring_id}"): {},
    ("PATCH", "/api/shopping/items/{item_id}"): {"checked": True},
    ("DELETE", "/api/shopping/items/{item_id}"): None,
    ("PATCH", "/api/recurring/{recurring_id}"): {"mode": "auto"},
    ("DELETE", "/api/recurring/{recurring_id}"): None,
    ("POST", "/api/imports/{job_id}/retry"): {},
    ("DELETE", "/api/imports/{job_id}"): None,
}
# Endpoints without an id: checked one by one in the tests below.
COLLECTIONS = {
    ("GET", "/api/recipes"),
    ("POST", "/api/recipes"),
    ("GET", "/api/recipes/lookup"),
    ("GET", "/api/tags"),
    ("GET", "/api/products"),
    ("GET", "/api/aisles"),
    ("GET", "/api/weeks"),
    ("GET", "/api/weeks/active"),
    ("POST", "/api/weeks/active/close"),
    ("GET", "/api/recurring"),
    ("POST", "/api/recurring"),
    ("GET", "/api/imports"),
    ("POST", "/api/imports"),
    ("GET", "/api/events"),
    ("PATCH", "/api/household"),
    ("GET", "/api/dinder/today"),
    ("POST", "/api/dinder/today/{meal_slot}/votes"),
    ("DELETE", "/api/dinder/today/{meal_slot}/votes/last"),
    ("POST", "/api/dinder/today/{meal_slot}/reset"),
}
# The admin dashboard (see test_admin.py), endpoints without household data, and the importer
# worker, which serves every household.
EXEMPT_PREFIXES = ("/api/admin/", "/api/auth/", "/api/health", "/api/imports/claim")
EXEMPT = {("POST", "/api/imports/{job_id}/complete"), ("POST", "/api/imports/{job_id}/fail")}


@pytest.fixture
def importer(app, client, monkeypatch):
    from fastapi.testclient import TestClient

    from dispensapp import config

    monkeypatch.setenv("DISPENSAPP_IMPORTER_TOKEN", "worker-secret")
    config.get_settings.cache_clear()
    with TestClient(app, headers={"Authorization": "Bearer worker-secret"}) as c:
        yield c


@pytest.fixture
def ids(client, week, importer):
    """One of everything in the first household."""
    recipe = make_recipe(client, "Hummus", [("ceci", 400, "g")], source_url=URL, tags=["segreto"])
    recipe = client.post(f"/api/recipes/{recipe['id']}/image", files=PNG).json()
    client.post(f"/api/weeks/{week['id']}/recipes", json={"recipe_id": recipe["id"]})
    recurring = client.post("/api/recurring", json={"name": "latte", "mode": "suggest"}).json()
    item = client.post(f"/api/weeks/{week['id']}/shopping/items", json={"text": "pane"}).json()
    client.patch(f"/api/products/{item['product_id']}", json={"aisle": "Reparto segreto"})
    job = client.post("/api/imports", json={"url": "https://example.com/altra"}).json()
    return {
        "recipe_id": recipe["id"],
        "name": recipe["image_url"].rsplit("/", 1)[1],
        "product_id": recipe["ingredients"][0]["product_id"],
        "week_id": week["id"],
        "recurring_id": recurring["id"],
        "item_id": item["id"],
        "job_id": job["id"],
    }


def _dump(tmp_path) -> dict[str, list]:
    with sqlite3.connect(tmp_path / "dispensapp.db") as db:
        tables = [t for (t,) in db.execute("SELECT name FROM sqlite_master WHERE type = 'table'")]
        return {t: db.execute(f'SELECT * FROM "{t}" ORDER BY 1').fetchall() for t in tables}


def test_every_endpoint_is_covered(app):
    routes = {
        (method.upper(), path)
        for path, operations in app.openapi()["paths"].items()
        for method in operations
        if not path.startswith(EXEMPT_PREFIXES)
    }
    assert routes - EXEMPT == BY_ID.keys() | COLLECTIONS


@pytest.mark.parametrize(("method", "path"), BY_ID)
def test_other_household_cannot_reach_by_id(stranger, client, ids, tmp_path, method, path):
    own = make_recipe(stranger, "Mia", [("riso", 1, "kg")])
    own_ids = {"{own_recipe_id}": own["id"], "{own_product_id}": own["ingredients"][0]["product_id"]}
    body = BY_ID[method, path]
    before = _dump(tmp_path)
    if body is PNG:
        r = stranger.post(path.format(**ids), files=PNG)
    else:
        payload = {k: own_ids.get(v, v) for k, v in body.items()} if body is not None else None
        r = stranger.request(method, path.format(**ids), json=payload)
    # Some deletes are idempotent and answer 204 for anything that does not exist.
    assert r.status_code == 404 or (method == "DELETE" and r.status_code == 204), r.text
    assert _dump(tmp_path) == before


def test_own_ids_cannot_be_mixed_with_foreign_ones(stranger, ids):
    week = stranger.get("/api/weeks/active").json()
    own = make_recipe(stranger, "Mia", [("riso", 1, "kg")])
    foreign_recipe = {"recipe_id": ids["recipe_id"]}
    assert stranger.post(f"/api/weeks/{week['id']}/recipes", json=foreign_recipe).status_code == 404
    own_product = own["ingredients"][0]["product_id"]
    r = stranger.post(f"/api/products/{own_product}/merge", json={"target_id": ids["product_id"]})
    assert r.status_code == 404
    r = stranger.post(f"/api/weeks/{week['id']}/shopping/suggestions/{ids['recurring_id']}")
    assert r.status_code == 404
    vote = {"recipe_id": ids["recipe_id"], "liked": True}
    assert stranger.post("/api/dinder/today/lunch/votes", json=vote).status_code == 409


def test_collections_start_empty(stranger, ids):
    for name in ("recipes", "products", "recurring", "imports", "tags", "weeks"):
        assert stranger.get(f"/api/{name}").json() == [], name
    assert stranger.get("/api/recipes", params={"q": "ceci"}).json() == []
    assert stranger.get("/api/recipes/lookup", params={"url": URL}).status_code == 404
    assert "Reparto segreto" not in stranger.get("/api/aisles").json()
    week = stranger.get("/api/weeks/active").json()
    assert week["id"] != ids["week_id"] and week["entries"] == []
    assert stranger.get(f"/api/weeks/{week['id']}/shopping").json()["suggestions"] == []


def test_same_recipe_link_and_product_in_both(client, stranger, ids):
    copy = make_recipe(stranger, "Hummus loro", [("ceci", 100, "g")], source_url=URL)
    product = copy["ingredients"][0]["product_id"]
    assert product != ids["product_id"]
    stranger.patch(f"/api/products/{product}", json={"is_pantry_staple": True})
    original = client.get(f"/api/recipes/{ids['recipe_id']}").json()["ingredients"][0]
    assert original["is_pantry_staple"] is False


def test_closing_a_week_leaves_the_others_open(client, stranger, ids):
    stranger.get("/api/weeks/active")
    stranger.post("/api/weeks/active/close")
    assert client.get("/api/weeks/active").json()["id"] == ids["week_id"]


def test_recurring_items_seed_only_their_household(client, stranger, ids):
    client.post("/api/recurring", json={"name": "uova", "mode": "auto"})
    week = stranger.post("/api/weeks/active/close").json()
    assert stranger.get(f"/api/weeks/{week['id']}/shopping").json()["sections"] == []


def test_dinder_waits_only_for_the_household(client, partner_client, stranger, week):
    recipe = make_recipe(client, "Pasta", [("pasta", 200, "g")])
    client.post(f"/api/weeks/{week['id']}/recipes", json={"recipe_id": recipe["id"]})
    vote = {"recipe_id": recipe["id"], "liked": True}
    client.post("/api/dinder/today/lunch/votes", json=vote)
    state = partner_client.post("/api/dinder/today/lunch/votes", json=vote).json()
    assert state["members"] == ["Lorenzo", "Giada"]
    assert [c["recipe"]["id"] for c in state["lunch"]["matched_mains"]] == [recipe["id"]]


def test_importer_keeps_households_apart(client, stranger, importer, ids):
    """The same link queued by two households becomes one recipe in each."""
    importer.post("/api/imports/claim")  # the job created by the `ids` fixture
    link = {"url": "https://example.com/zuppa"}
    jobs = {c: c.post("/api/imports", json=link).json() for c in (client, stranger)}
    assert jobs[client]["id"] != jobs[stranger]["id"]
    for c, hint in ((client, ["ceci"]), (stranger, [])):
        job = importer.post("/api/imports/claim").json()
        assert job["id"] == jobs[c]["id"]
        assert (job["products"], job["tags"]) == (hint, ["segreto"] if hint else [])
        body = {
            "attempt": job["attempt"],
            "recipe": {"title": "Zuppa", "ingredients": [{"name": "ceci", "qty": 1}]},
            "image_base64": base64.b64encode(b"img").decode(),
        }
        done = importer.post(f"/api/imports/{job['id']}/complete", json=body).json()
        assert c.get(f"/api/recipes/{done['recipe_id']}").status_code == 200
        other = stranger if c is client else client
        assert other.get(f"/api/recipes/{done['recipe_id']}").status_code == 404


def test_notifications_reach_only_the_household(client, stranger, monkeypatch, ids):
    from dispensapp.events import broker

    seen = []
    monkeypatch.setattr(broker, "publish", lambda household_id, topic, **_: seen.append(household_id))
    make_recipe(stranger, "Mia", [])
    assert set(seen) == {2}
    seen.clear()
    make_recipe(client, "Nostra", [])
    assert set(seen) == {1}


def test_queries_without_a_household_fail(client, ids):
    from dispensapp.db import get_engine

    with Session(get_engine()) as s:
        with pytest.raises(tenancy.MissingHouseholdError):
            s.exec(select(Recipe)).all()
        with pytest.raises(tenancy.MissingHouseholdError):
            s.get(Recipe, ids["recipe_id"])
        s.add(Product(name="x", label="X"))
        with pytest.raises(tenancy.MissingHouseholdError):
            s.flush()


def test_rows_cannot_be_created_for_another_household(client, stranger):
    from dispensapp.db import get_engine

    with Session(get_engine()) as s:
        tenancy.enter_household(s, s.get(Household, 1))
        s.add(Product(name="x", label="X", household_id=2))
        with pytest.raises(tenancy.MissingHouseholdError):
            s.flush()
