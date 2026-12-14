import pytest

from dispensapp.units import format_amounts, format_qty, italian_name_variants, parse_quick_add, to_base


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("latte", (None, None, "latte")),
        ("2 latte", (2, None, "latte")),
        ("500 g farina", (500, "g", "farina")),
        ("500g farina", (500, "g", "farina")),
        ("1,5 kg patate", (1.5, "kg", "patate")),
        ("2 cucchiai di zucchero", (2, "cucchiai", "zucchero")),
        ("farina 1 kg", (1, "kg", "farina")),
        ("uova x6", (6, None, "uova")),
        ("1/2 l latte", (0.5, "l", "latte")),
        ("2 carote", (2, None, "carote")),
        ("3 limoni", (3, None, "limoni")),
        ("caffè macinato", (None, None, "caffè macinato")),
    ],
)
def test_parse_quick_add(text, expected):
    assert parse_quick_add(text) == expected


@pytest.mark.parametrize(
    ("qty", "unit", "expected"),
    [
        (1, "kg", (1000, "g")),
        (2, "Grammi", (2, "g")),
        (1.5, "l", (1500, "ml")),
        (3, "cl", (30, "ml")),
        (2, "cucchiai", (2, "cucchiaio")),
        (None, "q.b.", (None, None)),
        (1, "manciata", (1, "manciata")),
        (4, None, (4, None)),
        (2, "pz", (2, None)),
        (3, "pezzi", (3, None)),
    ],
)
def test_to_base(qty, unit, expected):
    assert to_base(qty, unit) == expected


def test_format_qty():
    assert format_qty(1500, "g") == "1,5 kg"
    assert format_qty(250, "g") == "250 g"
    assert format_qty(2, None) == "2"
    assert format_qty(None, None) == ""
    assert format_qty(1 / 3, "cucchiaio") == "0,33 cucchiaio"


def test_format_amounts():
    assert format_amounts([{"qty": 4, "unit": None}, {"qty": 30, "unit": "g"}], 4, None) == "4 + 30 g"
    assert (
        format_amounts([{"qty": 500, "unit": "g"}, {"qty": None, "unit": None}], 500, "g")
        == "500 g + q.b."
    )
    assert format_amounts([{"qty": None, "unit": None}], None, None) == ""
    assert format_amounts([], 250, "g") == "250 g"


def test_italian_name_variants():
    assert "cipolla" in italian_name_variants("cipolle")
    assert "cipolle" in italian_name_variants("cipolla")
    assert "cipolla rossa" in italian_name_variants("cipolle rosse")
    assert "scalogno" in italian_name_variants("scalogni")
    assert "uovo" in italian_name_variants("uova")
