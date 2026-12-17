import json

import httpcore
import httpx
import pytest

from recipe_importer import llm, sources, web, worker
from recipe_importer.config import Settings
from recipe_importer.errors import ImportFailure, Unavailable
from recipe_importer.sources import Source

AISLES = ["Frutta e verdura", "Altro"]
SETTINGS = Settings("http://app", "t", "http://llm/v1", "k", "m", 5, None, "stt")


def item(**over):
    base = {"line": 1, "name": "ceci", "qty": 400, "unit": None, "note": None, "aisle": "Altro"}
    return {"source_name": over.get("name", base["name"]), **base, **over}


def answer(*ingredients, **over):
    base = {
        "is_recipe": True,
        "title": "Hummus",
        "tags": ["legumi"],
        "is_side": False,
        "has_meat_or_fish": False,
    }
    return {**base, "ingredients": list(ingredients), **over}


# --- links never reach the private network ---


@pytest.mark.parametrize(
    "address", ["127.0.0.1", "172.18.0.5", "10.0.0.1", "169.254.169.254", "100.64.0.1", "::1"]
)
def test_private_addresses_are_blocked(monkeypatch, address):
    monkeypatch.setattr(web.socket, "getaddrinfo", lambda *a, **k: [(0, 0, 0, "", (address, 80))])
    with pytest.raises(httpcore.ConnectError):
        web.public_address("innocent.example", 80)


def test_mixed_dns_answer_is_blocked(monkeypatch):
    infos = [(0, 0, 0, "", (a, 80)) for a in ("8.8.8.8", "172.18.0.5")]
    monkeypatch.setattr(web.socket, "getaddrinfo", lambda *a, **k: infos)
    with pytest.raises(web.BlockedAddress):
        web.public_address("rebind.example", 80)


def test_client_enforces_the_check():
    with web.client() as http, pytest.raises(httpx.ConnectError, match="not a public address"):
        http.get("http://127.0.0.1:9/")


# --- sources ---


def test_structured_page():
    data = {
        "@context": "https://schema.org",
        "@type": "Recipe",
        "name": "Hummus",
        "recipeYield": "4 porzioni",
        "totalTime": "PT15M",
        "image": "/hummus.jpg",
        "inLanguage": "it-IT",
        "recipeIngredient": ["400 g di ceci"],
    }
    html = f'<html lang="it"><script type="application/ld+json">{json.dumps(data)}</script></html>'
    source = sources.parse_page(html, "https://cookidoo.it/recipes/recipe/it-IT/r1")
    assert (source.ingredients, source.servings, source.minutes) == (["400 g di ceci"], 4, 15)
    assert source.image_url == "https://cookidoo.it/hummus.jpg"
    assert "Cookidoo" in source.notes[0]


def test_photo_numbers_are_removed_from_steps():
    data = {"@context": "https://schema.org", "@type": "Recipe", "name": "X", "recipeIngredient": ["1 uovo"]}
    data["recipeInstructions"] = ["Tritate il sedano 1 , per 5 minuti."]
    html = (
        f'<script type="application/ld+json">{json.dumps(data)}</script><div class="gz-content-recipe-step">'
        '<p>Tritate il sedano <span class="num-step">1</span>, per 5 minuti.</p></div>'
    )
    assert sources.parse_page(html, "https://example.com").steps == ["Tritate il sedano, per 5 minuti."]


def test_page_without_recipe():
    with pytest.raises(ImportFailure):
        sources.parse_page("<html><body>Ciao</body></html>", "https://example.com")


def test_login_sources_need_pasted_text():
    with pytest.raises(ImportFailure, match="TikTok"):
        sources.load("https://www.tiktok.com/@x/video/1", None, SETTINGS)
    assert sources.load("https://www.tiktok.com/@x/video/1", "400 g ceci", SETTINGS).source_type == "tiktok"


def test_captions_prefer_the_spoken_language():
    track = lambda u: [{"ext": "vtt", "url": "no"}, {"ext": "json3", "url": u}]  # noqa: E731
    formats = [{"language": "en-US", "language_preference": 5}, {"language": "it", "language_preference": 10}]
    info = {
        "language": "en",
        "formats": formats,
        "automatic_captions": {"en-orig": track("dub"), "it-orig": track("orig")},
    }
    assert sources.caption_track(info) == "orig"
    assert sources.caption_track({**info, "subtitles": {"it": track("manual")}}) == "manual"
    assert sources.caption_track({"automatic_captions": {"en": track("translated")}}) is None
    payload = json.dumps({"events": [{"segs": [{"utf8": "due "}, {"utf8": "uova"}]}, {}]})
    assert sources.captions_text(payload) == "due uova"


# --- checks on the LLM output ---


def test_skipped_lines_are_restored_in_order():
    source = Source("web", language="it", ingredients=["400 g di ceci", "2 limoni"], steps=["Frulla."])
    recipe = llm.build_recipe(source, answer(item(line=2, name="limoni", qty=2)))
    assert [i["name"] for i in recipe["ingredients"]] == ["400 g di ceci", "limoni"]
    assert "Da controllare: 400 g di ceci" in recipe["notes"]
    assert recipe["steps_md"] == "1. Frulla."


def test_invented_quantity_is_flagged_and_invented_unit_dropped():
    source = Source("web", language="it", ingredients=["Uova medie 6", "farina"], steps=["x"])
    recipe = llm.build_recipe(
        source, answer(item(name="uova", qty=6, unit=llm.Unit.foglia), item(line=2, name="farina", qty=200))
    )
    assert recipe["ingredients"][0]["unit"] is None
    assert recipe["notes"] == "⚠️ Da controllare: farina."


@pytest.mark.parametrize(
    ("qty", "text"),
    [(0.5, "mezzo limone"), (0.5, "½ limone"), (1.5, "1 1/2 tazze"), (1000, "1.000 g"), (1.5, "1,5 kg")],
)
def test_supported_quantities(qty, text):
    assert llm._is_supported(qty, text)


@pytest.mark.parametrize(
    ("unit", "text", "expected"),
    [
        ("g", "250g farina", True),
        ("g", "2 gnocchi", False),
        ("cucchiaio", "2 cucchiai olio", True),
        ("cucchiaio", "2 cucchiaini olio", False),
        ("spicchio", "1 spicchio", True),
        ("pizzico", "2 pizzichi", True),
        ("l", "1/2 l acqua", True),
    ],
)
def test_units(unit, text, expected):
    assert llm._has_unit(llm.Unit(unit), text) is expected


@pytest.mark.parametrize(
    ("source", "proposed", "expected"),
    [
        ("olio extravergine d'oliva", "olio evo", "olio evo"),
        ("olio extravergine di oliva", "olio evo", "olio evo"),
        ("sale fino", "sale", "sale"),
        ("cipolle rosse", "cipolla rossa", "cipolla rossa"),
        ("uovo", "uova", "uova"),
        ("lenticchie precotte", "ceci", "lenticchie precotte"),
        ("cipolle", "cipolla rossa", "cipolle"),
        ("spezie", "paprika", "spezie"),
        ("latte di cocco", "cocco", "latte di cocco"),
    ],
)
def test_catalog_name_must_match_the_source(source, proposed, expected):
    assert llm.product_name(source, proposed) == expected


def test_ingredients_missing_from_the_source_are_flagged():
    source = Source("youtube", language="it", text="Tagliamo le cipolle e uniamo lo zenzero")
    recipe = llm.build_recipe(
        source,
        answer(
            item(raw_text="zenzero", name="zenzero", qty=None),
            item(raw_text="farina", name="farina", qty=None),
            item(raw_text="cipolle", name="cipolla rossa", qty=None),
            steps=["Cuocere."],
        ),
    )
    assert "Da controllare: farina." in recipe["notes"]
    assert recipe["ingredients"][2]["name"] == "cipolle"
    assert "non indica le quantità" in recipe["notes"]


def test_not_a_recipe():
    with pytest.raises(ImportFailure):
        llm.build_recipe(Source("youtube", text="vlog"), answer(is_recipe=False))


def test_meat_is_flagged():
    recipe = llm.build_recipe(
        Source("web", ingredients=["400 g"], steps=["x"]),
        answer(item(), has_meat_or_fish=True, tags=["vegetariano", "primo"]),
    )
    assert recipe["notes"].startswith("⚠️ Contiene carne o pesce.")
    assert recipe["tags"] == ["primo"]


def test_extract_request_and_unavailable(monkeypatch):
    sent = {}
    content = json.dumps(answer(item()))

    def post(url, json, **_):
        sent.update(json)
        return httpx.Response(200, json={"choices": [{"message": {"content": content}}]})

    monkeypatch.setattr(llm.httpx, "post", post)
    source = Source("web", language="it", ingredients=["400 ceci"], steps=["Frulla."])
    assert llm.extract(source, AISLES, [], [], SETTINGS)["ingredients"][0]["qty"] == 400
    schema = sent["response_format"]["json_schema"]["schema"]
    assert schema["additionalProperties"] is False
    assert "steps" not in schema["properties"]

    monkeypatch.setattr(llm.httpx, "post", lambda *a, **k: httpx.Response(503))
    with pytest.raises(Unavailable):
        llm.extract(source, AISLES, [], [], SETTINGS)


# --- worker ---


def test_worker_reports_failures(monkeypatch):
    job = {"id": 7, "attempt": 2, "url": "https://www.tiktok.com/x", "text": None}
    job |= {"aisles": AISLES, "tags": [], "products": []}
    calls = []

    def handler(request):
        calls.append((request.url.path, json.loads(request.content or b"null")))
        return httpx.Response(200, json=job)

    with httpx.Client(base_url="http://app", transport=httpx.MockTransport(handler)) as app:
        assert worker.run_once(app, SETTINGS) is True
    path, body = calls[1]
    assert path == "/api/imports/7/fail"
    assert body["attempt"] == 2 and "TikTok" in body["error"]
