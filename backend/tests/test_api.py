from datetime import UTC, date, datetime, timedelta

from conftest import items, make_recipe

from dispensapp.models import ShoppingItem
from dispensapp.services.planning import active_week_start


def test_requires_auth(app):
    from fastapi.testclient import TestClient

    with TestClient(app) as anon:
        assert anon.get("/api/recipes").status_code == 401


def test_login_rejects_wrong_password(client):
    r = client.post("/api/auth/login", json={"username": "lorenzo", "password": "nope"})
    assert r.status_code == 401


def test_bearer_token(client, app):
    from fastapi.testclient import TestClient

    token = client.post("/api/auth/token").json()["token"]
    with TestClient(app) as agent:
        r = agent.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"})
        assert r.json()["username"] == "lorenzo"
        assert agent.get("/api/auth/me", headers={"Authorization": "Bearer wrong"}).status_code == 401


def test_active_week_rolls_over_on_sunday():
    assert active_week_start(date(2026, 12, 6)) == date(2026, 12, 7)  # Sunday -> next Monday
    assert active_week_start(date(2026, 12, 9)) == date(2026, 12, 7)  # Wednesday


def test_recipe_import_dedupes_by_source_url(client):
    url = "https://www.tiktok.com/@x/video/1"
    first = make_recipe(client, "Hummus", [("ceci", 400, "g")], source_url=url, source_type="tiktok")
    r = client.post("/api/recipes", json={"title": "Hummus again", "source_url": url})
    assert r.status_code == 409
    assert r.json()["id"] == first["id"]
    assert client.get("/api/recipes/lookup", params={"url": url}).json()["id"] == first["id"]


def test_search_matches_ingredients(client):
    make_recipe(client, "Hummus", [("Ceci", 400, "g")])
    make_recipe(client, "Pasta al pomodoro", [("pasta", 200, "g")])
    titles = [r["title"] for r in client.get("/api/recipes", params={"q": "ceci"}).json()]
    assert titles == ["Hummus"]


def test_drafts_hidden_from_default_catalog(client):
    make_recipe(client, "Da rivedere", [], status="draft")
    assert client.get("/api/recipes").json() == []
    assert len(client.get("/api/recipes", params={"status": "draft"}).json()) == 1


def test_plan_aggregates_and_scales(client, week):
    hummus = make_recipe(client, "Hummus", [("ceci", 400, "g"), ("limone", 1, None)], servings=4)
    curry = make_recipe(client, "Curry", [("ceci", 0.2, "kg"), ("latte di cocco", 400, "ml")])
    for r in (hummus, curry):
        client.post(f"/api/weeks/{week['id']}/recipes", json={"recipe_id": r["id"]})

    got = items(client, week["id"])
    # Hummus serves 4, household is 2: 200 g + 200 g from the curry.
    assert got[("ceci", "g")]["qty"] == 400
    assert {r["title"] for r in got[("ceci", "g")]["recipes"]} == {"Hummus", "Curry"}
    # Half a lemon from the scaled hummus still means buying one.
    assert got[("limone", None)]["qty"] == 1
    assert got[("latte di cocco", "ml")]["display_qty"] == "400 ml"


def test_pantry_staples_are_listed_separately(client, week):
    r = make_recipe(client, "Pasta", [("pasta", 200, "g"), ("sale", None, "q.b.")])
    client.post(f"/api/weeks/{week['id']}/recipes", json={"recipe_id": r["id"]})
    salt = next(
        i for i in client.get("/api/recipes/" + str(r["id"])).json()["ingredients"] if i["name"] == "Sale"
    )
    client.patch(f"/api/products/{salt['product_id']}", json={"is_pantry_staple": True})

    data = client.get(f"/api/weeks/{week['id']}/shopping").json()
    labels = [i["label"] for s in data["sections"] for i in s["items"]]
    assert labels == ["Pasta"]
    assert [p["label"] for p in data["pantry_check"]] == ["Sale"]


def test_checked_state_survives_resync_but_resets_when_quantity_grows(client, week):
    a = make_recipe(client, "A", [("ceci", 200, "g"), ("cipolla", 1, None)])
    b = make_recipe(client, "B", [("ceci", 100, "g")])
    c = make_recipe(client, "C", [("pane", 1, None)])
    client.post(f"/api/weeks/{week['id']}/recipes", json={"recipe_id": a["id"]})
    got = items(client, week["id"])
    for key in [("ceci", "g"), ("cipolla", None)]:
        client.patch(f"/api/shopping/items/{got[key]['id']}", json={"checked": True})

    client.post(f"/api/weeks/{week['id']}/recipes", json={"recipe_id": c["id"]})
    got = items(client, week["id"])
    assert got[("ceci", "g")]["checked"] and got[("cipolla", None)]["checked"]

    client.post(f"/api/weeks/{week['id']}/recipes", json={"recipe_id": b["id"]})
    got = items(client, week["id"])
    assert got[("ceci", "g")]["qty"] == 300 and not got[("ceci", "g")]["checked"]
    assert got[("cipolla", None)]["checked"]

    client.delete(f"/api/weeks/{week['id']}/recipes/{a['id']}")
    got = items(client, week["id"])
    assert ("cipolla", None) not in got
    assert got[("ceci", "g")]["qty"] == 100


def test_editing_recipe_updates_planned_list(client, week):
    r = make_recipe(client, "Hummus", [("ceci", 200, "g")])
    client.post(f"/api/weeks/{week['id']}/recipes", json={"recipe_id": r["id"]})
    client.put(
        f"/api/recipes/{r['id']}",
        json={"title": "Hummus", "servings": 2, "ingredients": [{"name": "ceci", "qty": 300, "unit": "g"}]},
    )
    assert items(client, week["id"])[("ceci", "g")]["qty"] == 300
    client.delete(f"/api/recipes/{r['id']}")
    assert items(client, week["id"]) == {}


def test_manual_items_parse_and_merge(client, week):
    client.post(f"/api/weeks/{week['id']}/shopping/items", json={"text": "latte"})
    client.post(f"/api/weeks/{week['id']}/shopping/items", json={"text": "2 latte"})
    client.post(f"/api/weeks/{week['id']}/shopping/items", json={"text": "500 g farina"})
    got = items(client, week["id"])
    assert got[("latte", None)]["qty"] == 3
    assert got[("farina", "g")]["qty"] == 500
    assert got[("latte", None)]["source"] == "manual"


def test_recipe_items_cannot_be_deleted(client, week):
    r = make_recipe(client, "Hummus", [("ceci", 200, "g")])
    client.post(f"/api/weeks/{week['id']}/recipes", json={"recipe_id": r["id"]})
    item = items(client, week["id"])[("ceci", "g")]
    assert client.delete(f"/api/shopping/items/{item['id']}").status_code == 409


def test_stale_offline_toggle_is_ignored(client, week):
    item = client.post(f"/api/weeks/{week['id']}/shopping/items", json={"text": "pane"}).json()
    now = datetime.now(UTC)
    client.patch(f"/api/shopping/items/{item['id']}", json={"checked": True, "at": now.isoformat()})
    stale = (now - timedelta(minutes=5)).isoformat()
    r = client.patch(f"/api/shopping/items/{item['id']}", json={"checked": False, "at": stale})
    assert r.json()["checked"] is True
    assert r.json()["checked_by"] == "Lorenzo"


def test_recurring_items_and_new_week_seeding(client, week, session):
    client.post("/api/recurring", json={"name": "latte", "qty": 2, "mode": "auto"})
    client.post("/api/recurring", json={"name": "caffè", "qty": 1, "mode": "suggest"})
    data = client.get(f"/api/weeks/{week['id']}/shopping").json()
    assert [i["label"] for s in data["sections"] for i in s["items"]] == ["Latte"]
    assert [s["label"] for s in data["suggestions"]] == ["Caffè"]

    sug = data["suggestions"][0]["recurring_id"]
    client.post(f"/api/weeks/{week['id']}/shopping/suggestions/{sug}")
    assert client.get(f"/api/weeks/{week['id']}/shopping").json()["suggestions"] == []

    # Leave a manual item unchecked: it moves to next week, along with the auto recurring item.
    client.post(f"/api/weeks/{week['id']}/shopping/items", json={"text": "cracker"})
    bought = client.post(f"/api/weeks/{week['id']}/shopping/items", json={"text": "biscotti"}).json()
    client.patch(f"/api/shopping/items/{bought['id']}", json={"checked": True})

    next_start = date.fromisoformat(week["week_start"]) + timedelta(days=7)
    nxt = client.get(f"/api/weeks/by-date/{next_start}").json()
    labels = sorted(
        i["label"]
        for s in client.get(f"/api/weeks/{nxt['id']}/shopping").json()["sections"]
        for i in s["items"]
    )
    assert labels == ["Cracker", "Latte"]
    assert session.get(ShoppingItem, bought["id"]).checked


def test_week_view_lists_entries(client, week):
    r = make_recipe(client, "Hummus", [("ceci", 200, "g")])
    out = client.post(f"/api/weeks/{week['id']}/recipes", json={"recipe_id": r["id"], "servings": 4}).json()
    assert out["entries"][0]["servings"] == 4
    assert out["household_servings"] == 2
    assert out["entries"][0]["added_by"] == "Lorenzo"
    assert out["open_items"] == 1
    cooked = client.patch(f"/api/weeks/{week['id']}/recipes/{r['id']}", json={"cooked": True}).json()
    assert cooked["entries"][0]["cooked"] is True
    planned = client.get("/api/recipes").json()[0]["last_planned"]
    assert planned == week["week_start"]


def test_plan_servings_are_whole_household_meals(client, week):
    # DISPENSAPP_HOUSEHOLD_SERVINGS=2: any client value is rounded up to a multiple of 2.
    r = make_recipe(client, "Hummus", [("ceci", 200, "g")])
    url = f"/api/weeks/{week['id']}/recipes"
    assert client.post(url, json={"recipe_id": r["id"], "servings": 3}).json()["entries"][0]["servings"] == 4
    assert client.patch(f"{url}/{r['id']}", json={"servings": 1}).json()["entries"][0]["servings"] == 2
    assert client.patch(f"{url}/{r['id']}", json={"servings": 5}).json()["entries"][0]["servings"] == 6
    # Recipe is for 2: 6 planned servings triple the ingredients.
    assert items(client, week["id"])[("ceci", "g")]["qty"] == 600


def test_common_pantry_products_skip_the_list(client, week):
    r = make_recipe(
        client, "Insalata", [("pomodori", 3, None), ("olio extravergine", None, "q.b."), ("sale", None, None)]
    )
    client.post(f"/api/weeks/{week['id']}/recipes", json={"recipe_id": r["id"]})
    data = client.get(f"/api/weeks/{week['id']}/shopping").json()
    assert [i["label"] for s in data["sections"] for i in s["items"]] == ["Pomodori"]
    assert sorted(p["label"] for p in data["pantry_check"]) == ["Olio extravergine", "Sale"]
    # An explicit manual add still lands on the list.
    client.post(f"/api/weeks/{week['id']}/shopping/items", json={"text": "sale grosso"})
    assert ("sale grosso", None) in items(client, week["id"])


def test_weights_are_not_rounded(client, week):
    r = make_recipe(client, "Riso", [("riso", 150, "g"), ("curry", 1, "cucchiaio")], servings=3)
    client.post(f"/api/weeks/{week['id']}/recipes", json={"recipe_id": r["id"]})
    got = items(client, week["id"])
    assert got[("riso", "g")]["qty"] == 100
    assert got[("curry", "cucchiaio")]["display_qty"] == "0,67 cucchiaio"


def test_side_dish_flag_round_trips_and_shows_in_week(client, week):
    side = make_recipe(client, "Patate al forno", [("patate", 500, "g")], is_side=True)
    main = make_recipe(client, "Hummus", [("ceci", 200, "g")])
    assert side["is_side"] is True and main["is_side"] is False
    client.post(f"/api/weeks/{week['id']}/recipes", json={"recipe_id": side["id"]})
    out = client.post(f"/api/weeks/{week['id']}/recipes", json={"recipe_id": main["id"]}).json()
    assert {e["recipe"]["title"]: e["recipe"]["is_side"] for e in out["entries"]} == {
        "Patate al forno": True,
        "Hummus": False,
    }
    # Side dishes still feed the shopping list.
    assert ("patate", "g") in items(client, week["id"])
