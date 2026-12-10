import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session


@pytest.fixture
def app(tmp_path, monkeypatch):
    monkeypatch.setenv("DISPENSAPP_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("DISPENSAPP_COOKIE_SECURE", "false")
    monkeypatch.setenv("DISPENSAPP_HOUSEHOLD_SERVINGS", "2")
    from dispensapp import config, db

    config.get_settings.cache_clear()
    db.get_engine.cache_clear()
    db.migrate()
    from dispensapp.main import create_app

    yield create_app(run_migrations=False)
    db.get_engine().dispose()
    config.get_settings.cache_clear()
    db.get_engine.cache_clear()


@pytest.fixture
def session(app):
    from dispensapp.db import get_engine

    with Session(get_engine()) as s:
        yield s


def _make_user(username: str, display: str) -> None:
    from dispensapp.db import get_engine
    from dispensapp.models import User
    from dispensapp.security import hash_password

    with Session(get_engine()) as s:
        s.add(User(username=username, display_name=display, password_hash=hash_password("password123")))
        s.commit()


@pytest.fixture
def client(app):
    _make_user("lorenzo", "Lorenzo")
    _make_user("giada", "Giada")
    with TestClient(app) as c:
        r = c.post("/api/auth/login", json={"username": "lorenzo", "password": "password123"})
        assert r.status_code == 200
        yield c


@pytest.fixture
def partner_client(app, client):
    with TestClient(app) as c:
        r = c.post("/api/auth/login", json={"username": "giada", "password": "password123"})
        assert r.status_code == 200
        yield c


@pytest.fixture
def week(client):
    return client.get("/api/weeks/active").json()


def make_recipe(client, title, ingredients, servings=2, **extra):
    body = {
        "title": title,
        "servings": servings,
        "ingredients": [{"name": n, "qty": q, "unit": u} for n, q, u in ingredients],
        **extra,
    }
    r = client.post("/api/recipes", json=body)
    assert r.status_code == 201, r.text
    return r.json()


def items(client, week_id):
    data = client.get(f"/api/weeks/{week_id}/shopping").json()
    return {(i["label"].lower(), i["unit"]): i for s in data["sections"] for i in s["items"]}
