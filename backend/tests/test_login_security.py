import pytest
from fastapi.testclient import TestClient

from dispensapp import throttle
from dispensapp.throttle import LoginThrottle, client_key


def _login(client, password="nope", username="lorenzo", ip=None):
    headers = {"CF-Connecting-IP": ip} if ip else {}
    return client.post(
        "/api/auth/login", json={"username": username, "password": password}, headers=headers
    ).status_code


@pytest.fixture
def behind_proxy(monkeypatch):
    from dispensapp import config

    monkeypatch.setenv("DISPENSAPP_CLIENT_IP_HEADER", "CF-Connecting-IP")
    config.get_settings.cache_clear()


def test_blocks_client_after_too_many_failures(client):
    assert [_login(client) for _ in range(throttle.MAX_PER_CLIENT)] == [401] * throttle.MAX_PER_CLIENT
    r = client.post("/api/auth/login", json={"username": "lorenzo", "password": "password123"})
    assert r.status_code == 429
    assert 0 < int(r.headers["Retry-After"]) <= throttle.WINDOW_SECONDS + 1
    # Whoever is already signed in keeps working.
    assert client.get("/api/auth/me").status_code == 200


def test_limit_follows_the_proxied_client(client, behind_proxy):
    for _ in range(throttle.MAX_PER_CLIENT):
        _login(client, ip="203.0.113.1")
    assert _login(client, "password123", ip="203.0.113.1") == 429
    assert _login(client, "password123", ip="203.0.113.2") == 200


def test_header_is_ignored_unless_configured(client):
    for n in range(throttle.MAX_PER_CLIENT):
        _login(client, ip=f"203.0.113.{n}")
    assert _login(client, ip="203.0.113.200") == 429


def test_account_limit_covers_distributed_guesses(client, behind_proxy):
    for n in range(throttle.MAX_PER_ACCOUNT):
        assert _login(client, ip=f"198.51.100.{n}") == 401
    assert _login(client, ip="203.0.113.1") == 429
    assert _login(client, "password123", "giada", ip="203.0.113.1") == 200


def test_successful_logins_do_not_count(client):
    assert {_login(client, "password123") for _ in range(throttle.MAX_PER_CLIENT + 5)} == {200}


def test_attempts_expire(monkeypatch):
    now = 1000.0
    monkeypatch.setattr(throttle.time, "monotonic", lambda: now)
    t = LoginThrottle()
    for _ in range(throttle.MAX_PER_CLIENT):
        assert t.acquire("a", "x") == 0
    assert t.acquire("a", "x") > 0
    now += throttle.WINDOW_SECONDS
    assert t.acquire("a", "x") == 0


def test_client_key_groups_ipv6_by_network():
    assert client_key("2001:db8::1") == client_key("2001:db8::ffff") != client_key("2001:db8:0:1::1")
    assert client_key("::ffff:203.0.113.1") == "203.0.113.1"


@pytest.mark.parametrize("enabled", [False, True])
def test_api_docs_are_opt_in(app, monkeypatch, enabled):
    from dispensapp import config
    from dispensapp.main import create_app

    monkeypatch.setenv("DISPENSAPP_API_DOCS", str(enabled))
    config.get_settings.cache_clear()
    with TestClient(create_app(run_migrations=False)) as c:
        for path in ("/docs", "/openapi.json"):
            assert c.get(path).status_code == (200 if enabled else 404)
