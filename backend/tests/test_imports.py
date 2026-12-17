import base64
from datetime import timedelta

import pytest
from conftest import make_recipe
from fastapi.testclient import TestClient

from dispensapp.models import ImportJob, utcnow
from dispensapp.services.imports import LEASE, MAX_ATTEMPTS, normalize_url

URL = "https://example.com/ricetta"


@pytest.fixture
def worker(app, client, monkeypatch):
    from dispensapp import config

    monkeypatch.setenv("DISPENSAPP_IMPORTER_TOKEN", "worker-secret")
    config.get_settings.cache_clear()
    with TestClient(app, headers={"Authorization": "Bearer worker-secret"}) as c:
        yield c


def claim(worker):
    r = worker.post("/api/imports/claim")
    return r.json() if r.status_code == 200 else None


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("https://youtu.be/dQw4w9WgXcQ?si=abc", "https://www.youtube.com/watch?v=dQw4w9WgXcQ"),
        ("https://youtube.com/shorts/dQw4w9WgXcQ", "https://www.youtube.com/watch?v=dQw4w9WgXcQ"),
        ("https://Example.com/a?utm_source=x&id=2#top", "https://example.com/a?id=2"),
        ("Guarda qui! https://www.tiktok.com/@x/video/1?_r=1 bello", "https://www.tiktok.com/@x/video/1"),
        ("cookidoo.it/recipes/recipe/it-IT/r1", "https://cookidoo.it/recipes/recipe/it-IT/r1"),
    ],
)
def test_normalize_url(raw, expected):
    assert normalize_url(raw) == expected


@pytest.mark.parametrize(
    "raw", ["ciao", "due parole.it", "https://user:pw@example.com/", "file:///etc/passwd"]
)
def test_normalize_url_rejects(raw):
    with pytest.raises(ValueError):
        normalize_url(raw)


def test_disabled_without_token(client):
    assert client.post("/api/imports", json={"url": URL}).status_code == 503
    assert client.post("/api/imports/claim", headers={"Authorization": "Bearer "}).status_code == 401


def test_worker_and_user_credentials_are_separate(client, worker):
    assert client.post("/api/imports/claim").status_code == 401
    assert worker.get("/api/recipes").status_code == 401


def test_import_flow_creates_draft(client, worker):
    job = client.post("/api/imports", json={"url": URL + "?utm_source=x"}).json()
    assert client.post("/api/imports", json={"url": URL}).json()["id"] == job["id"]
    claimed = claim(worker)
    assert (claimed["id"], claimed["url"]) == (job["id"], URL)
    assert claim(worker) is None

    body = {
        "attempt": claimed["attempt"],
        # The worker cannot publish directly nor attach the recipe to another link.
        "recipe": {"title": "Hummus", "status": "ready", "source_url": "https://evil.test"},
        "image_base64": base64.b64encode(b"img").decode(),
        "image_type": "image/png",
    }
    done = worker.post(f"/api/imports/{job['id']}/complete", json=body).json()
    recipe = client.get(f"/api/recipes/{done['recipe_id']}").json()
    assert (recipe["status"], recipe["source_url"]) == ("draft", URL)
    assert client.get(recipe["image_url"]).content == b"img"
    assert client.get("/api/imports").json()[0]["recipe_title"] == "Hummus"

    r = client.post("/api/imports", json={"url": URL})
    assert (r.status_code, r.json()["id"]) == (409, recipe["id"])

    # The queue history must not block deleting the recipe.
    assert client.delete(f"/api/recipes/{recipe['id']}").status_code == 204
    assert client.get("/api/imports").json()[0]["recipe_id"] is None


def test_existing_recipe_is_not_queued(client, worker):
    existing = make_recipe(client, "Hummus", [], source_url=URL)
    r = client.post("/api/imports", json={"url": URL})
    assert (r.status_code, r.json()["id"]) == (409, existing["id"])


def test_fail_and_retry_with_text(client, worker):
    job = client.post("/api/imports", json={"url": URL}).json()
    attempt = claim(worker)["attempt"]
    worker.post(f"/api/imports/{job['id']}/fail", json={"attempt": attempt, "error": "Login richiesto"})
    assert client.get("/api/imports").json()[0]["error"] == "Login richiesto"
    assert client.post(f"/api/imports/{job['id']}/retry", json={"text": "400 g ceci"}).status_code == 200
    assert claim(worker)["text"] == "400 g ceci"


def test_expired_lease_is_reclaimed_then_abandoned(client, worker, session):
    job = client.post("/api/imports", json={"url": URL}).json()
    for expected in range(1, MAX_ATTEMPTS + 1):
        assert claim(worker)["attempt"] == expected
        row = session.get(ImportJob, job["id"], populate_existing=True)
        row.updated_at = utcnow() - LEASE - timedelta(seconds=1)
        session.add(row)
        session.commit()
    stale = worker.post(f"/api/imports/{job['id']}/fail", json={"attempt": 1, "error": "x"})
    assert stale.status_code == 409
    assert claim(worker) is None
    assert client.get("/api/imports").json()[0]["status"] == "failed"


def test_restarted_worker_recovers_its_job(client, worker):
    job = client.post("/api/imports", json={"url": URL}).json()
    claim(worker)
    assert claim(worker) is None
    assert worker.post("/api/imports/claim?recover=true").json()["id"] == job["id"]
