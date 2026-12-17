import io
import json
import re
import sqlite3
import zipfile
from datetime import timedelta

import pytest
from conftest import _make_user, make_recipe, sign_in
from fastapi.testclient import TestClient
from sqlmodel import select

from dispensapp.models import AccessLink, User, utcnow

PNG = {"file": ("a.png", io.BytesIO(b"img"), "image/png")}


@pytest.fixture
def admin(client, session):
    user = session.get(User, 1)
    user.is_admin = True
    session.add(user)
    session.commit()
    return client


@pytest.fixture
def anonymous(app):
    with TestClient(app) as c:
        yield c


def household(admin, name):
    return next(h for h in admin.get("/api/admin/households").json() if h["name"] == name)


def invite(admin, household_id, username="mamma", name="Mamma"):
    body = {"username": username, "display_name": name}
    r = admin.post(f"/api/admin/households/{household_id}/accounts", json=body)
    assert r.status_code == 201, r.text
    return r.json()


def accept(client, token, password="password123"):
    return client.post("/api/auth/link/accept", json={"token": token, "password": password})


def test_only_the_admin_session_gets_in(app, admin, partner_client, anonymous):
    endpoints = [
        (method.upper(), re.sub(r"{\w+}", "1", path))
        for path, operations in app.openapi()["paths"].items()
        for method in operations
        if path.startswith("/api/admin/")
    ]
    assert len(endpoints) >= 12
    token = admin.post("/api/auth/token").json()["token"]
    for method, path in endpoints:
        assert partner_client.request(method, path).status_code == 403, path
        assert anonymous.request(method, path).status_code == 401, path
        by_token = anonymous.request(method, path, headers={"Authorization": f"Bearer {token}"})
        assert by_token.status_code == 403, path


def test_invite_a_new_household_end_to_end(admin, anonymous):
    home = admin.post("/api/admin/households", json={"name": "Mamma e papà", "servings": 3}).json()
    assert home["modules"] == ["imports"]
    assert admin.post("/api/admin/households", json={"name": "mamma e papà"}).status_code == 409
    invited = invite(admin, home["id"])
    assert invited["account"]["pending"] is True
    token = invited["link"]["token"]

    assert anonymous.post("/api/auth/link", json={"token": token}).json() == {
        "username": "mamma",
        "display_name": "Mamma",
        "household": "Mamma e papà",
        "is_invite": True,
    }
    login = {"username": "mamma", "password": ""}
    assert anonymous.post("/api/auth/login", json=login).status_code == 401
    assert accept(anonymous, token, "corta").status_code == 422
    me = accept(anonymous, token).json()
    assert (me["household"]["name"], me["household"]["servings"]) == ("Mamma e papà", 3)
    assert me["is_admin"] is False

    # Signed in, in an empty household, and able to make a shopping list.
    assert anonymous.get("/api/recipes").json() == []
    week = anonymous.get("/api/weeks/active").json()
    r = anonymous.post(f"/api/weeks/{week['id']}/shopping/items", json={"text": "2 latte"})
    assert r.status_code == 201
    assert anonymous.get("/api/dinder/today").status_code == 403
    # The link works once.
    assert accept(anonymous, token).status_code == 410
    assert anonymous.post("/api/auth/link", json={"token": token}).status_code == 410


def test_links_expire_and_can_be_replaced_or_revoked(admin, anonymous, session):
    account = invite(admin, 1)
    url = f"/api/admin/accounts/{account['account']['id']}/link"
    first, second = account["link"]["token"], admin.post(url).json()["token"]
    assert anonymous.post("/api/auth/link", json={"token": first}).status_code == 410
    assert admin.delete(url).status_code == 204
    assert accept(anonymous, second).status_code == 410
    third = admin.post(url).json()["token"]
    link = session.exec(select(AccessLink)).one()
    link.expires_at = utcnow() - timedelta(seconds=1)
    session.add(link)
    session.commit()
    assert accept(anonymous, third).status_code == 410
    assert household(admin, "Casa")["members"][-1]["link_expires_at"] is None


def test_password_reset_signs_out_only_when_used(app, admin, partner_client, anonymous):
    token = admin.post("/api/admin/accounts/2/link").json()["token"]
    assert partner_client.get("/api/auth/me").status_code == 200
    assert anonymous.post("/api/auth/link", json={"token": token}).json()["is_invite"] is False
    assert accept(anonymous, token, "password-nuova").status_code == 200
    assert partner_client.get("/api/auth/me").status_code == 401
    assert anonymous.get("/api/auth/me").json()["username"] == "giada"


def test_disabled_account(app, admin, partner_client):
    token = partner_client.post("/api/auth/token").json()["token"]
    assert admin.patch("/api/admin/accounts/2", json={"disabled": True}).json()["disabled"] is True
    assert partner_client.get("/api/auth/me").status_code == 401
    bearer = {"Authorization": f"Bearer {token}"}
    assert partner_client.get("/api/recipes", headers=bearer).status_code == 401
    login = {"username": "giada", "password": "password123"}
    assert partner_client.post("/api/auth/login", json=login).status_code == 403
    assert admin.post("/api/admin/accounts/2/link").status_code == 409
    assert admin.get("/api/dinder/today").json()["members"] == ["Lorenzo"]
    admin.patch("/api/admin/accounts/2", json={"disabled": False})
    assert partner_client.post("/api/auth/login", json=login).status_code == 200
    assert admin.patch("/api/admin/accounts/1", json={"disabled": True}).status_code == 409


def test_pending_invitations_do_not_block_dinder_and_can_be_withdrawn(admin):
    account = invite(admin, 1)["account"]
    assert admin.get("/api/dinder/today").json()["members"] == ["Lorenzo", "Giada"]
    assert admin.delete(f"/api/admin/accounts/{account['id']}").status_code == 204
    assert admin.delete("/api/admin/accounts/2").status_code == 409
    assert len(household(admin, "Casa")["members"]) == 2


def test_moving_an_account_moves_only_the_person(admin, partner_client, week):
    recipe = make_recipe(partner_client, "Riso", [("riso", 200, "g")])
    partner_client.post(f"/api/weeks/{week['id']}/recipes", json={"recipe_id": recipe["id"]})
    other = admin.post("/api/admin/households", json={"name": "Altra"}).json()
    admin.patch("/api/admin/accounts/2", json={"household_id": other["id"]})
    assert partner_client.get("/api/recipes").json() == []
    # The history keeps the name.
    assert admin.get("/api/weeks/active").json()["entries"][0]["added_by"] == "Giada"
    assert admin.get("/api/dinder/today").json()["members"] == ["Lorenzo"]


def test_modules_are_switched_per_household(admin, stranger):
    home = household(admin, "Altra casa")
    r = admin.patch(f"/api/admin/households/{home['id']}", json={"modules": []})
    assert r.json()["modules"] == []
    assert stranger.get("/api/auth/me").json()["household"]["modules"] == []
    assert stranger.get("/api/imports").status_code == 403
    assert admin.get("/api/imports").status_code == 200
    unknown = admin.patch(f"/api/admin/households/{home['id']}", json={"modules": ["x"]})
    assert unknown.status_code == 422


def test_copy_recipes(admin, stranger, tmp_path):
    hummus = make_recipe(
        admin, "Hummus", [("ceci", 400, "g")], source_url="https://example.com/h", tags=["legumi"]
    )
    admin.post(f"/api/recipes/{hummus['id']}/image", files=PNG)
    product = hummus["ingredients"][0]["product_id"]
    admin.patch(f"/api/products/{product}", json={"aisle": "Legumi e conserve", "is_pantry_staple": True})
    make_recipe(admin, "Zuppa", [("patate", 1, "kg")])
    make_recipe(admin, "Bozza", [], status="draft")
    make_recipe(admin, "Pappa", [], kind="pet")
    make_recipe(stranger, "zuppa", [])  # already there with the same title
    home = household(admin, "Altra casa")["id"]
    assert [r["title"] for r in admin.get("/api/admin/households/1/recipes").json()] == ["Hummus", "Zuppa"]

    url = f"/api/admin/households/{home}/copy-recipes"
    assert admin.post(url, json={"source_id": home}).status_code == 422
    only = {"source_id": 1, "recipe_ids": [hummus["id"]]}
    assert admin.post(url, json=only).json() == {"copied": 1, "skipped": 0}
    assert admin.post(url, json={"source_id": 1}).json() == {"copied": 0, "skipped": 2}

    copy = next(r for r in stranger.get("/api/recipes").json() if r["title"] == "Hummus")
    copy = stranger.get(f"/api/recipes/{copy['id']}").json()
    ingredient = copy["ingredients"][0]
    assert (ingredient["aisle"], ingredient["is_pantry_staple"]) == ("Legumi e conserve", False)
    assert copy["tags"] == ["legumi"]
    # Independent copies: deleting the original leaves the photo of the other one.
    admin.delete(f"/api/recipes/{hummus['id']}")
    assert stranger.get(copy["image_url"]).content == b"img"


def test_export_contains_only_that_household(admin, stranger):
    mine = make_recipe(admin, "Segreta", [("ceci", 1, "kg")])
    theirs = make_recipe(stranger, "Torta", [("farina", 300, "g")])
    theirs = stranger.post(f"/api/recipes/{theirs['id']}/image", files=PNG).json()
    r = admin.get(f"/api/admin/households/{household(admin, 'Altra casa')['id']}/export")
    assert "dispensapp-altra-casa-" in r.headers["content-disposition"]
    with zipfile.ZipFile(io.BytesIO(r.content)) as archive:
        raw = archive.read("data.json").decode()
        assert set(archive.namelist()) == {"data.json", "images/" + theirs["image_url"].rsplit("/", 1)[1]}
    data = json.loads(raw)
    assert [x["title"] for x in data["recipe"]] == ["Torta"]
    assert [x["name"] for x in data["product"]] == ["farina"]
    assert [m["username"] for m in data["members"]] == ["anna"]
    assert mine["title"] not in raw and "scrypt" not in raw


def test_disable_then_delete_household(app, admin, stranger, tmp_path, session):
    _make_user("bruno", "Bruno")  # used in the first household, then moved
    with sign_in(app, "bruno") as bruno:
        week = bruno.get("/api/weeks/active").json()
        recipe = make_recipe(bruno, "Riso", [("riso", 200, "g")])
        bruno.post(f"/api/weeks/{week['id']}/recipes", json={"recipe_id": recipe["id"]})
        vote = {"recipe_id": recipe["id"], "liked": True}
        bruno.post("/api/dinder/today/lunch/votes", json=vote)
        bruno_id = bruno.get("/api/auth/me").json()["id"]
    home = household(admin, "Altra casa")["id"]
    admin.patch(f"/api/admin/accounts/{bruno_id}", json={"household_id": home})

    cake = make_recipe(stranger, "Torta", [("farina", 300, "g")])
    cake = stranger.post(f"/api/recipes/{cake['id']}/image", files=PNG).json()
    their_week = stranger.get("/api/weeks/active").json()["id"]
    stranger.post(f"/api/weeks/{their_week}/recipes", json={"recipe_id": cake["id"]})
    stranger.post("/api/dinder/today/lunch/votes", json={"recipe_id": cake["id"], "liked": True})
    stranger.post("/api/recurring", json={"name": "latte"})
    before = admin.get("/api/recipes").json()

    url = f"/api/admin/households/{home}"
    assert admin.delete(url, params={"confirm": "Altra casa"}).status_code == 409
    admin.patch(url, json={"disabled": True})
    assert stranger.get("/api/auth/me").status_code == 401
    admin.patch(url, json={"disabled": False})
    assert stranger.get("/api/auth/me").status_code == 200
    admin.patch(url, json={"disabled": True})
    assert admin.delete(url, params={"confirm": "Altra"}).status_code == 422
    assert admin.delete(url, params={"confirm": "Altra casa"}).status_code == 204

    assert [h["name"] for h in admin.get("/api/admin/households").json()] == ["Casa"]
    assert admin.get("/api/recipes").json() == before
    assert list((tmp_path / "images").iterdir()) == []
    with sqlite3.connect(tmp_path / "dispensapp.db") as db:
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []
        counts = [
            db.execute(f"SELECT count(*) FROM {t}").fetchone()[0] for t in ("user", "weekplan", "dindervote")
        ]
    assert counts == [2, 1, 0]


def test_admin_household_is_protected(admin):
    assert admin.patch("/api/admin/households/1", json={"disabled": True}).status_code == 409
    assert admin.delete("/api/admin/households/1", params={"confirm": "Casa"}).status_code == 409
