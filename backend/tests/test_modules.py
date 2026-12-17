import pytest
from conftest import items, make_recipe, sign_in
from sqlmodel import Session

from dispensapp import tenancy
from dispensapp.models import Household, Module
from dispensapp.services import households


def set_modules(*modules, household_id=1):
    from dispensapp.db import get_engine

    with Session(get_engine()) as s:
        household = s.get(Household, household_id)
        tenancy.enter_household(s, household)
        households.set_modules(s, household, set(modules))
        s.commit()


def test_new_households_start_without_pets_and_dinder(app, session):
    household = Household(name="Nuova")
    session.add(household)
    session.commit()
    assert household.modules == ["imports"]


@pytest.mark.parametrize(
    ("module", "method", "path", "body"),
    [
        (Module.dinder, "GET", "/api/dinder/today", None),
        (Module.dinder, "POST", "/api/dinder/today/lunch/votes", {"recipe_id": 1, "liked": True}),
        (Module.dinder, "POST", "/api/dinder/today/lunch/reset", {"scope": "all"}),
        (Module.dinder, "DELETE", "/api/dinder/today/lunch/votes/last", None),
        (Module.imports, "GET", "/api/imports", None),
        (Module.imports, "POST", "/api/imports", {"url": "https://example.com/a"}),
        (Module.imports, "POST", "/api/imports/1/retry", {}),
        (Module.imports, "DELETE", "/api/imports/1", None),
        (Module.pets, "GET", "/api/recipes?kind=pet", None),
        (Module.pets, "GET", "/api/tags?kind=pet", None),
        (Module.pets, "POST", "/api/recipes", {"title": "Pappa", "kind": "pet"}),
    ],
)
def test_endpoints_of_a_module_that_is_off(client, module, method, path, body):
    assert client.request(method, path, json=body).status_code != 403
    set_modules(*(set(Module) - {module}))
    assert client.request(method, path, json=body).status_code == 403


def test_switching_pets_off_and_on_keeps_recipes_and_plan(client, week):
    human = make_recipe(client, "Riso", [("riso", 200, "g")])
    pet = make_recipe(client, "Pappa", [("riso", 100, "g"), ("pollo", 50, "g")], servings=1, kind="pet")
    for recipe, servings in ((human, 2), (pet, 3)):
        body = {"recipe_id": recipe["id"], "servings": servings}
        client.post(f"/api/weeks/{week['id']}/recipes", json=body)
    planned = client.get("/api/weeks/active").json()["entries"]
    sections = client.get(f"/api/weeks/{week['id']}/shopping").json()["sections"]
    rice = next(i for s in sections for i in s["items"] if not i["for_pets"])
    client.patch(f"/api/shopping/items/{rice['id']}", json={"checked": True})

    set_modules(Module.dinder)
    current = client.get("/api/weeks/active").json()
    assert [e["recipe"]["title"] for e in current["entries"]] == ["Riso"]
    assert current["open_items"] == 0
    assert list(items(client, week["id"])) == [("riso", "g")]
    assert client.get(f"/api/recipes/{pet['id']}").status_code == 404
    add = client.post(f"/api/weeks/{week['id']}/recipes", json={"recipe_id": pet["id"]})
    assert add.status_code == 404
    # Planning something else must not bring pet rows back.
    other = make_recipe(client, "Pasta", [("pasta", 200, "g")])
    client.post(f"/api/weeks/{week['id']}/recipes", json={"recipe_id": other["id"]})
    assert ("pollo", "g") not in items(client, week["id"])
    client.delete(f"/api/weeks/{week['id']}/recipes/{other['id']}")

    set_modules(Module.pets)
    assert client.get("/api/weeks/active").json()["entries"] == planned
    restored = items(client, week["id"])
    assert restored["pollo", "g"]["qty"] == 150
    assert client.get("/api/weeks/active").json()["open_items"] == 2  # rice and chicken for pets


def test_merging_products_used_by_hidden_pet_recipes(client, week):
    pet = make_recipe(client, "Pappa", [("pollo intero", 50, "g")], servings=1, kind="pet")
    human = make_recipe(client, "Brodo", [("gallina", 50, "g")])
    client.post(f"/api/weeks/{week['id']}/recipes", json={"recipe_id": pet["id"]})
    source, target = (r["ingredients"][0]["product_id"] for r in (pet, human))
    set_modules()
    assert client.post(f"/api/products/{source}/merge", json={"target_id": target}).status_code == 200
    set_modules(Module.pets)
    assert client.get(f"/api/recipes/{pet['id']}").json()["ingredients"][0]["product_id"] == target


def test_servings_keep_the_number_of_meals(client, partner_client, week):
    recipe = make_recipe(client, "Riso", [("riso", 200, "g")], servings=2)
    url = f"/api/weeks/{week['id']}/recipes"
    client.post(url, json={"recipe_id": recipe["id"], "servings": 4})
    client.patch(f"{url}/{recipe['id']}", json={"cooked_units": 1})
    assert client.patch("/api/household", json={"servings": 3}).json()["servings"] == 3
    entry = partner_client.get("/api/weeks/active").json()["entries"][0]
    assert (entry["servings"], entry["units"], entry["cooked_units"]) == (6, 2, 1)
    assert items(client, week["id"])["riso", "g"]["qty"] == 600
    assert client.patch("/api/household", json={"servings": 0}).status_code == 422


def test_servings_do_not_change_other_households(client, stranger):
    client.patch("/api/household", json={"servings": 5})
    assert stranger.get("/api/auth/me").json()["household"]["servings"] == 2


def test_profile_and_password(app, client):
    assert client.patch("/api/auth/me", json={"display_name": " Lori "}).json()["display_name"] == "Lori"
    assert client.patch("/api/auth/me", json={"display_name": "  "}).status_code == 422
    with sign_in(app, "lorenzo") as other_device:
        change = {"current": "sbagliata", "new": "nuova-password"}
        assert client.post("/api/auth/password", json=change).status_code == 403
        change["current"] = "password123"
        assert client.post("/api/auth/password", json=change | {"new": "corta"}).status_code == 422
        assert client.post("/api/auth/password", json=change).status_code == 204
        assert client.get("/api/auth/me").status_code == 200
        assert other_device.get("/api/auth/me").status_code == 401
    login = {"username": "lorenzo", "password": "nuova-password"}
    assert client.post("/api/auth/login", json=login).status_code == 200
