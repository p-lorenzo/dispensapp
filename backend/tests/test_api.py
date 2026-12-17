from datetime import UTC, datetime, timedelta

from conftest import items, make_recipe

from dispensapp.models import ShoppingItem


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


def test_close_active_week_archives_and_starts_clean(client, week):
    main = make_recipe(client, "Pasta", [("pasta", 200, "g")])
    side = make_recipe(client, "Patate", [("patate", 400, "g")], is_side=True)
    pet = make_recipe(client, "Pollo cani", [("pollo", 250, "g")], servings=1, kind="pet")
    for r in (main, side, pet):
        client.post(f"/api/weeks/{week['id']}/recipes", json={"recipe_id": r["id"]})
    client.post(f"/api/weeks/{week['id']}/shopping/items", json={"text": "cracker"})

    closed_resp = client.post("/api/weeks/active/close")
    assert closed_resp.status_code == 200
    new_week = closed_resp.json()
    assert new_week["id"] != week["id"]
    assert new_week["is_active"] is True
    assert new_week["closed_at"] is None
    assert new_week["entries"] == []
    assert items(client, new_week["id"]) == {}

    # Old week is archived and still preserves recipe history (last_planned).
    old_week = client.get(f"/api/weeks/{week['id']}").json()
    assert old_week["is_active"] is False
    assert old_week["closed_at"] is not None
    assert client.get(f"/api/recipes/{main['id']}").json()["last_planned"] == week["week_start"]

    # Active week stays the same new week on subsequent fetches.
    assert client.get("/api/weeks/active").json()["id"] == new_week["id"]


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

    # Unchecked manual items are cleared on manual week close; only auto recurring items are seeded.
    client.post(f"/api/weeks/{week['id']}/shopping/items", json={"text": "cracker"})
    bought = client.post(f"/api/weeks/{week['id']}/shopping/items", json={"text": "biscotti"}).json()
    client.patch(f"/api/shopping/items/{bought['id']}", json={"checked": True})

    nxt = client.post("/api/weeks/active/close").json()
    labels = sorted(
        i["label"]
        for s in client.get(f"/api/weeks/{nxt['id']}/shopping").json()["sections"]
        for i in s["items"]
    )
    assert labels == ["Latte"]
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


def test_pet_catalog_and_tags_are_separate_from_human(client):
    make_recipe(client, "Pasta", [("pasta", 200, "g")], tags=["veloce"])
    make_recipe(client, "Pollo e riso cani", [("pollo", 250, "g")], servings=1, kind="pet", tags=["pollo"])

    human = client.get("/api/recipes").json()
    pets = client.get("/api/recipes", params={"kind": "pet"}).json()
    assert [r["title"] for r in human] == ["Pasta"]
    assert [r["title"] for r in pets] == ["Pollo e riso cani"]
    assert pets[0]["kind"] == "pet"

    assert client.get("/api/tags").json() == ["veloce"]
    assert client.get("/api/tags", params={"kind": "pet"}).json() == ["pollo"]


def test_pet_recipes_scale_by_days_and_stay_separate_in_shopping_list(client, week):
    human = make_recipe(client, "Pollo al forno", [("pollo", 400, "g"), ("carote", 200, "g")], servings=2)
    pet_a = make_recipe(
        client,
        "Pollo e carote cani",
        [("pollo", 250, "g"), ("carote", 80, "g")],
        servings=1,
        kind="pet",
    )
    pet_b = make_recipe(
        client,
        "Tacchino e carote cani",
        [("tacchino", 200, "g"), ("carote", 50, "g")],
        servings=None,
        kind="pet",
    )

    # Adding a pet recipe defaults to 1 day (not rounded to household_servings=2).
    w = client.post(f"/api/weeks/{week['id']}/recipes", json={"recipe_id": pet_a["id"]}).json()
    assert w["entries"][0]["servings"] == 1

    # Select 4 days of pet_a and 3 days of pet_b, plus human recipe.
    client.patch(f"/api/weeks/{week['id']}/recipes/{pet_a['id']}", json={"servings": 4})
    client.post(f"/api/weeks/{week['id']}/recipes", json={"recipe_id": pet_b["id"], "servings": 3})
    client.post(f"/api/weeks/{week['id']}/recipes", json={"recipe_id": human["id"]})

    data = client.get(f"/api/weeks/{week['id']}/shopping").json()
    by_key = {(i["label"].lower(), i["unit"], i["for_pets"]): i for s in data["sections"] for i in s["items"]}

    # Human and pet rows stay separate even for the exact same product.
    assert by_key[("pollo", "g", False)]["qty"] == 400
    assert by_key[("pollo", "g", True)]["qty"] == 1000
    assert by_key[("pollo", "g", True)]["display_qty"] == "1 kg"
    assert by_key[("carote", "g", False)]["qty"] == 200
    # Two pet recipes sharing an ingredient DO aggregate within the pet row: 4*80 + 3*50 = 470 g.
    assert by_key[("carote", "g", True)]["qty"] == 470
    assert {r["title"] for r in by_key[("carote", "g", True)]["recipes"]} == {
        "Pollo e carote cani",
        "Tacchino e carote cani",
    }
    assert all(r["kind"] == "pet" for r in by_key[("carote", "g", True)]["recipes"])
    assert by_key[("tacchino", "g", True)]["qty"] == 600

    # Checked state is independent: increasing pet days (to odd 5) only unchecks the pet row.
    client.patch(f"/api/shopping/items/{by_key[('pollo', 'g', False)]['id']}", json={"checked": True})
    client.patch(f"/api/shopping/items/{by_key[('pollo', 'g', True)]['id']}", json={"checked": True})
    client.patch(f"/api/weeks/{week['id']}/recipes/{pet_a['id']}", json={"servings": 5})

    data2 = client.get(f"/api/weeks/{week['id']}/shopping").json()
    by_key2 = {
        (i["label"].lower(), i["unit"], i["for_pets"]): i for s in data2["sections"] for i in s["items"]
    }
    assert by_key2[("pollo", "g", False)]["checked"] is True
    assert by_key2[("pollo", "g", True)]["checked"] is False
    assert by_key2[("pollo", "g", True)]["qty"] == 1250


def test_migration_0003_backfills_existing_rows(tmp_path, monkeypatch):
    from alembic import command
    from sqlalchemy import text

    from dispensapp import config, db

    monkeypatch.setenv("DISPENSAPP_DATA_DIR", str(tmp_path))
    config.get_settings.cache_clear()
    db.get_engine.cache_clear()
    try:
        cfg = db.alembic_config()
        command.upgrade(cfg, "0002")
        with db.get_engine().begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO product (name, label, is_pantry_staple, created_at) "
                    "VALUES ('riso', 'Riso', 0, '2026-12-06 10:00:00')"
                )
            )
            conn.execute(
                text(
                    "INSERT INTO recipe "
                    "(title, source_type, steps_md, notes, tags, status, is_side, created_at, updated_at) "
                    "VALUES ('Risotto', 'manual', '', '', '[]', 'ready', 0, "
                    "'2026-12-06 10:00:00', '2026-12-06 10:00:00')"
                )
            )
            conn.execute(
                text(
                    "INSERT INTO weekplan (week_start, created_at) "
                    "VALUES ('2026-12-07', '2026-12-06 10:00:00')"
                )
            )
            conn.execute(
                text(
                    "INSERT INTO shoppingitem "
                    "(week_plan_id, product_id, source, recipe_ids, checked, updated_at, created_at) "
                    "VALUES (1, 1, 'recipe', '[1]', 0, '2026-12-06 10:00:00', '2026-12-06 10:00:00')"
                )
            )
        command.upgrade(cfg, "head")
        with db.get_engine().connect() as conn:
            assert conn.execute(text("SELECT kind FROM recipe WHERE id = 1")).scalar_one() == "human"
            assert conn.execute(text("SELECT for_pets FROM shoppingitem WHERE id = 1")).scalar_one() == 0
    finally:
        db.get_engine().dispose()
        config.get_settings.cache_clear()
        db.get_engine.cache_clear()


def _entry(week_out, recipe_id):
    return next(e for e in week_out["entries"] if e["recipe"]["id"] == recipe_id)


def test_pet_days_are_cooked_a_few_at_a_time(client, week):
    pet = make_recipe(client, "Pollo cani", [("pollo", 300, "g")], servings=1, kind="pet")
    url = f"/api/weeks/{week['id']}/recipes"
    e = _entry(client.post(url, json={"recipe_id": pet["id"], "servings": 5}).json(), pet["id"])
    assert (e["units"], e["cooked_units"], e["cooked"]) == (5, 0, False)

    e = _entry(client.patch(f"{url}/{pet['id']}", json={"cooked_units": 3}).json(), pet["id"])
    assert (e["units"], e["cooked_units"], e["cooked"]) == (5, 3, False)
    # The shopping list still covers the whole plan: what was bought is not undone.
    assert items(client, week["id"])[("pollo", "g")]["qty"] == 1500

    e = _entry(client.patch(f"{url}/{pet['id']}", json={"cooked_units": 9}).json(), pet["id"])
    assert (e["cooked_units"], e["cooked"]) == (5, True)

    # Planning fewer days than already cooked keeps the count consistent.
    e = _entry(client.patch(f"{url}/{pet['id']}", json={"servings": 2}).json(), pet["id"])
    assert (e["units"], e["cooked_units"], e["cooked"]) == (2, 2, True)


def test_human_meals_are_cooked_in_household_units(client, week):
    r = make_recipe(client, "Hummus", [("ceci", 200, "g")])
    url = f"/api/weeks/{week['id']}/recipes"
    e = _entry(client.post(url, json={"recipe_id": r["id"], "servings": 6}).json(), r["id"])
    assert (e["units"], e["cooked_units"]) == (3, 0)

    e = _entry(client.patch(f"{url}/{r['id']}", json={"cooked_units": 1}).json(), r["id"])
    assert (e["units"], e["cooked_units"], e["cooked"]) == (3, 1, False)

    # The legacy boolean still works: all meals done, or none.
    e = _entry(client.patch(f"{url}/{r['id']}", json={"cooked": True}).json(), r["id"])
    assert (e["cooked_units"], e["cooked"]) == (3, True)
    e = _entry(client.patch(f"{url}/{r['id']}", json={"cooked": False}).json(), r["id"])
    assert (e["cooked_units"], e["cooked"]) == (0, False)


def test_migration_0005_archives_older_weeks_and_creates_dinder(tmp_path, monkeypatch):
    from alembic import command
    from sqlalchemy import text

    from dispensapp import config, db

    monkeypatch.setenv("DISPENSAPP_DATA_DIR", str(tmp_path))
    config.get_settings.cache_clear()
    db.get_engine.cache_clear()
    try:
        cfg = db.alembic_config()
        command.upgrade(cfg, "0004")
        with db.get_engine().begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO weekplan (week_start, created_at) "
                    "VALUES ('2026-11-30', '2026-11-30 10:00:00')"
                )
            )
            conn.execute(
                text(
                    "INSERT INTO weekplan (week_start, created_at) "
                    "VALUES ('2026-12-07', '2026-12-07 10:00:00')"
                )
            )
        command.upgrade(cfg, "head")
        with db.get_engine().connect() as conn:
            rows = conn.execute(text("SELECT id, closed_at FROM weekplan ORDER BY id")).all()
            assert rows[0][1] is not None
            assert rows[1][1] is None
            assert conn.execute(text("SELECT count(*) FROM dindersession")).scalar_one() == 0
            assert conn.execute(text("SELECT count(*) FROM dindervote")).scalar_one() == 0
    finally:
        db.get_engine().dispose()
        config.get_settings.cache_clear()
        db.get_engine.cache_clear()


def test_dinder_round_progression_secrecy_and_matching(client, partner_client, week):
    m1 = make_recipe(client, "Pasta", [("pasta", 200, "g")], servings=2)
    m2 = make_recipe(client, "Curry", [("ceci", 400, "g")], servings=4)
    m_cooked = make_recipe(client, "Zuppa", [("lenticchie", 200, "g")])
    s1 = make_recipe(client, "Patate", [("patate", 500, "g")], is_side=True)
    s_cooked = make_recipe(client, "Insalata", [("lattuga", 1, None)], is_side=True)
    pet = make_recipe(client, "Pollo cani", [("pollo", 250, "g")], servings=1, kind="pet")

    for r in (m1, m2, m_cooked, s1, s_cooked, pet):
        client.post(f"/api/weeks/{week['id']}/recipes", json={"recipe_id": r["id"]})
    client.patch(f"/api/weeks/{week['id']}/recipes/{m_cooked['id']}", json={"cooked": True})
    client.patch(f"/api/weeks/{week['id']}/recipes/{s_cooked['id']}", json={"cooked": True})

    # Initial state: 2 uncooked mains + 1 uncooked side; pet and cooked recipes excluded.
    state = client.get("/api/dinder/today").json()
    lunch = state["lunch"]
    assert state["household_ready"] is True
    assert lunch["current_round"] == "mains"
    assert [c["recipe"]["title"] for c in lunch["remaining_mains"]] == ["Pasta", "Curry"]
    assert [c["recipe"]["title"] for c in lunch["remaining_sides"]] == ["Patate"]
    # Curry is 4 servings, planned for 2 -> ingredients scaled to 200 g.
    assert lunch["remaining_mains"][1]["ingredients"] == ["200 g Ceci"]
    assert lunch["matched_mains"] is None
    assert lunch["matched_sides"] is None

    # Lorenzo swipes mains -> transitions automatically to sides round.
    s = client.post(
        "/api/dinder/today/lunch/votes", json={"recipe_id": m1["id"], "liked": True}
    ).json()["lunch"]
    assert s["current_round"] == "mains" and s["voted_count"] == 1
    s = client.post(
        "/api/dinder/today/lunch/votes", json={"recipe_id": m2["id"], "liked": False}
    ).json()["lunch"]
    assert s["current_round"] == "sides" and s["my_completed"] is False

    # Lorenzo finishes sides -> waiting for Giada, matches stay hidden.
    s = client.post(
        "/api/dinder/today/lunch/votes", json={"recipe_id": s1["id"], "liked": True}
    ).json()["lunch"]
    assert s["my_completed"] is True
    assert s["results_ready"] is False
    assert s["waiting_for"] == ["Giada"]
    assert s["matched_mains"] is None
    assert s["matched_sides"] is None

    # Giada checks before swiping: still hidden.
    g0 = partner_client.get("/api/dinder/today").json()["lunch"]
    assert g0["my_completed"] is False
    assert g0["results_ready"] is False
    assert g0["matched_mains"] is None

    # Giada likes Pasta, likes Curry, likes Patate -> Pasta & Patate match; Curry stays hidden.
    partner_client.post("/api/dinder/today/lunch/votes", json={"recipe_id": m1["id"], "liked": True})
    partner_client.post("/api/dinder/today/lunch/votes", json={"recipe_id": m2["id"], "liked": True})
    g_done = partner_client.post(
        "/api/dinder/today/lunch/votes", json={"recipe_id": s1["id"], "liked": True}
    ).json()["lunch"]
    assert g_done["results_ready"] is True
    assert [c["recipe"]["title"] for c in g_done["matched_mains"]] == ["Pasta"]
    assert [c["recipe"]["title"] for c in g_done["matched_sides"]] == ["Patate"]

    # Marking a matched recipe cooked keeps it visible in results with cooked=True.
    client.patch(f"/api/weeks/{week['id']}/recipes/{m1['id']}", json={"cooked": True})
    after_cook = client.get("/api/dinder/today").json()["lunch"]
    assert after_cook["matched_mains"][0]["recipe"]["id"] == m1["id"]
    assert after_cook["matched_mains"][0]["cooked"] is True


def test_dinder_undo_reset_zero_matches_and_week_close(client, partner_client, week):
    m1 = make_recipe(client, "Pasta", [("pasta", 200, "g")])
    m2 = make_recipe(client, "Riso", [("riso", 200, "g")])
    for r in (m1, m2):
        client.post(f"/api/weeks/{week['id']}/recipes", json={"recipe_id": r["id"]})

    # Vote + undo mid-session.
    s1 = client.post(
        "/api/dinder/today/dinner/votes", json={"recipe_id": m1["id"], "liked": True}
    ).json()["dinner"]
    assert s1["voted_count"] == 1 and s1["can_undo"] is True
    s_undone = client.delete("/api/dinder/today/dinner/votes/last").json()["dinner"]
    assert s_undone["voted_count"] == 0 and s_undone["can_undo"] is False

    # Disjoint likes -> 0 matches revealed.
    client.post("/api/dinder/today/dinner/votes", json={"recipe_id": m1["id"], "liked": True})
    client.post("/api/dinder/today/dinner/votes", json={"recipe_id": m2["id"], "liked": False})
    partner_client.post("/api/dinder/today/dinner/votes", json={"recipe_id": m1["id"], "liked": False})
    res = partner_client.post(
        "/api/dinder/today/dinner/votes", json={"recipe_id": m2["id"], "liked": True}
    ).json()["dinner"]
    assert res["results_ready"] is True
    assert res["matched_mains"] == []
    assert res["matched_sides"] == []

    # Once revealed, undo and scope="me" reset are rejected; scope="all" resets cleanly.
    assert client.delete("/api/dinder/today/dinner/votes/last").status_code == 409
    assert client.post("/api/dinder/today/dinner/reset", json={"scope": "me"}).status_code == 409
    reset_state = client.post("/api/dinder/today/dinner/reset", json={"scope": "all"}).json()["dinner"]
    assert reset_state["results_ready"] is False
    assert reset_state["my_completed"] is False
    assert reset_state["voted_count"] == 0

    # Deleting a recipe that has votes does not violate FK constraints.
    client.post("/api/dinder/today/dinner/votes", json={"recipe_id": m1["id"], "liked": True})
    assert client.delete(f"/api/recipes/{m1['id']}").status_code == 204

    # Closing the week resets Dinder to the newly opened week.
    new_week = client.post("/api/weeks/active/close").json()
    fresh = client.get("/api/dinder/today").json()
    assert fresh["week_id"] == new_week["id"]
    assert fresh["dinner"]["total_count"] == 0


def test_dinder_requires_at_least_two_users(app):
    from conftest import _make_user
    from fastapi.testclient import TestClient

    _make_user("solo", "Solo")
    with TestClient(app) as solo:
        login = solo.post("/api/auth/login", json={"username": "solo", "password": "password123"})
        assert login.status_code == 200
        week = solo.get("/api/weeks/active").json()
        r = make_recipe(solo, "Pasta", [("pasta", 200, "g")])
        solo.post(f"/api/weeks/{week['id']}/recipes", json={"recipe_id": r["id"]})
        done = solo.post("/api/dinder/today/lunch/votes", json={"recipe_id": r["id"], "liked": True}).json()
        assert done["household_ready"] is False
        assert done["lunch"]["my_completed"] is True
        assert done["lunch"]["results_ready"] is False
        assert done["lunch"]["matched_mains"] is None


def test_pz_and_multi_unit_aggregate_into_single_shopping_row(client, week):
    # "pz" normalizes to bare count (None), and singular/plural ("cipolle" -> "cipolla") reuses Product.
    r1 = make_recipe(client, "Peperoni", [("cipolla", 2, None), ("patate", 500, "g")])
    r2 = make_recipe(client, "Burger", [("cipolle", 2, "pz"), ("patate", None, "q.b.")])
    r3 = make_recipe(client, "Risotto", [("cipolla", 30, "g")])
    for r in (r1, r2, r3):
        client.post(f"/api/weeks/{week['id']}/recipes", json={"recipe_id": r["id"]})

    data = client.get(f"/api/weeks/{week['id']}/shopping").json()
    all_items = [i for s in data["sections"] for i in s["items"]]
    onions = [i for i in all_items if "cipoll" in i["label"].lower()]
    potatoes = [i for i in all_items if "patat" in i["label"].lower()]

    assert len(onions) == 1
    assert onions[0]["display_qty"] == "4 + 30 g"
    assert {r["title"] for r in onions[0]["recipes"]} == {"Peperoni", "Burger", "Risotto"}

    assert len(potatoes) == 1
    assert potatoes[0]["display_qty"] == "500 g + q.b."

    # Checking the combined row survives adding an unrelated recipe, but unchecks when an extra unit grows.
    client.patch(f"/api/shopping/items/{onions[0]['id']}", json={"checked": True})
    r4 = make_recipe(client, "Sugo", [("cipolla", 50, "g")])
    client.post(f"/api/weeks/{week['id']}/recipes", json={"recipe_id": r4["id"]})
    data2 = client.get(f"/api/weeks/{week['id']}/shopping").json()
    onion2 = next(i for s in data2["sections"] for i in s["items"] if "cipoll" in i["label"].lower())
    assert onion2["display_qty"] == "4 + 80 g"
    assert onion2["checked"] is False


def test_merge_products_consolidates_recipes_and_shopping(client, week, session):
    from dispensapp.models import Product

    # Simulate two pre-existing duplicate products in the DB.
    p_target = Product(household_id=1, name="cipolla", label="Cipolla", aisle="Frutta e verdura")
    p_source = Product(household_id=1, name="cipolla dorata", label="Cipolla dorata")
    session.add(p_target)
    session.add(p_source)
    session.commit()
    session.refresh(p_target)
    session.refresh(p_source)

    r1 = make_recipe(client, "A", [("cipolla", 2, None)])
    r2 = make_recipe(client, "B", [("cipolla dorata", 30, "g")])
    client.post(f"/api/weeks/{week['id']}/recipes", json={"recipe_id": r1["id"]})
    client.post(f"/api/weeks/{week['id']}/recipes", json={"recipe_id": r2["id"]})

    res = client.post(f"/api/products/{p_source.id}/merge", json={"target_id": p_target.id})
    assert res.status_code == 200
    assert res.json()["id"] == p_target.id

    data = client.get(f"/api/weeks/{week['id']}/shopping").json()
    all_items = [i for s in data["sections"] for i in s["items"]]
    assert len(all_items) == 1
    assert all_items[0]["label"] == "Cipolla"
    assert all_items[0]["display_qty"] == "2 + 30 g"
    assert {r["title"] for r in all_items[0]["recipes"]} == {"A", "B"}
    assert client.get(f"/api/recipes/{r2['id']}").json()["ingredients"][0]["name"] == "Cipolla"
