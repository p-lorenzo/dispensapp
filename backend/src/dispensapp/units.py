"""Italian unit aliases, base-unit conversion and quick-add parsing.

Only mass and volume are converted (kg->g, l/cl->ml). Kitchen units such as
"cucchiaio" are canonicalised but never converted: guessing grams per spoon
would make the shopping list wrong in a way nobody notices.
"""

import math
import re

# alias -> (canonical unit, factor to the canonical unit)
_ALIASES: dict[str, tuple[str, float]] = {}


def _register(canonical: str, factor: float, *aliases: str) -> None:
    _ALIASES[canonical] = (canonical, 1)
    for alias in aliases:
        _ALIASES[alias] = (canonical, factor)


_register("g", 1, "gr", "grammi", "grammo", "gramm")
_register("g", 1000, "kg", "chili", "chilo", "kilo", "chilogrammi")
_register("ml", 1, "millilitri", "millilitro")
_register("ml", 10, "cl", "centilitri")
_register("ml", 100, "dl", "decilitri")
_register("ml", 1000, "l", "lt", "litro", "litri")
_register("cucchiaio", 1, "cucchiai", "cucchiaio raso", "cucchiai rasi", "tbsp")
_register("cucchiaino", 1, "cucchiaini", "tsp", "cc")
_register("pz", 1, "pezzo", "pezzi", "pz.", "unità")
_register("spicchio", 1, "spicchi")
_register("bicchiere", 1, "bicchieri")
_register("tazza", 1, "tazze", "cup", "cups")
_register("pizzico", 1, "pizzichi")
_register("mazzetto", 1, "mazzetti", "mazzo", "mazzi")
_register("foglia", 1, "foglie")
_register("fetta", 1, "fette")
_register("barattolo", 1, "barattoli", "scatola", "scatole", "lattina", "lattine")
_register("confezione", 1, "confezioni", "conf", "conf.", "pacco", "pacchi", "busta", "buste")
_register("bottiglia", 1, "bottiglie")
_register("vasetto", 1, "vasetti")

# Units bought as whole pieces: aggregated amounts are rounded up on the list
# (half a lemon from a scaled recipe still means buying one). Spoons and pinches
# are not here: they describe usage, not something you buy.
COUNTABLE_UNITS = {
    None,
    "pz",
    "spicchio",
    "mazzetto",
    "foglia",
    "fetta",
    "barattolo",
    "confezione",
    "bottiglia",
    "vasetto",
}

# Products almost every kitchen has; new products with these names start as pantry staples.
DEFAULT_PANTRY = {
    "sale",
    "sale fino",
    "sale grosso",
    "pepe",
    "pepe nero",
    "olio",
    "olio extravergine",
    "olio extravergine d'oliva",
    "olio evo",
    "olio di oliva",
    "olio d'oliva",
    "acqua",
    "aceto",
    "aceto di vino",
    "bicarbonato",
}

# "quanto basta": no quantity, the item just needs to be there.
_QB = {"q.b.", "qb", "q.b", "quanto basta"}


def normalize_unit(unit: str | None) -> tuple[str | None, float]:
    """Return (canonical unit, multiplier). Unknown units are kept lowercased."""
    if unit is None:
        return None, 1
    key = " ".join(unit.strip().lower().split())
    if not key or key in _QB:
        return None, 1
    return _ALIASES.get(key, (key, 1))


def to_base(qty: float | None, unit: str | None) -> tuple[float | None, str | None]:
    if unit is not None and " ".join(unit.strip().lower().split()) in _QB:
        return None, None
    canonical, factor = normalize_unit(unit)
    if qty is None:
        return None, canonical
    return qty * factor, canonical


def round_for_shopping(qty: float | None, unit: str | None) -> float | None:
    if qty is None or unit not in COUNTABLE_UNITS:
        return qty
    return float(math.ceil(qty - 1e-9))


def normalize_name(name: str) -> str:
    return " ".join(name.strip().lower().split())


def format_qty(qty: float | None, unit: str | None) -> str:
    """Human display, e.g. 1500 g -> "1,5 kg"."""
    if qty is None:
        return unit or ""
    if unit == "g" and qty >= 1000:
        qty, unit = qty / 1000, "kg"
    elif unit == "ml" and qty >= 1000:
        qty, unit = qty / 1000, "l"
    number = f"{round(qty, 2):g}".replace(".", ",")
    return f"{number} {unit}" if unit else number


_NUMBER = r"(\d+/\d+|\d+(?:[.,]\d+)?)"
_UNIT_WORDS = sorted((re.escape(a) for a in _ALIASES), key=len, reverse=True)
_UNIT = rf"(?:\s*({'|'.join(_UNIT_WORDS)})\b\.?)?"
_LEADING = re.compile(rf"^\s*{_NUMBER}{_UNIT}\s*(?:di\s+|d')?(.+?)\s*$", re.IGNORECASE)
_TRAILING = re.compile(rf"^\s*(.+?)\s+{_NUMBER}{_UNIT}\s*$", re.IGNORECASE)
_TIMES = re.compile(r"^\s*(.+?)\s*[x×]\s*(\d+)\s*$", re.IGNORECASE)


def _to_float(raw: str) -> float:
    if "/" in raw:
        num, den = raw.split("/")
        return int(num) / int(den)
    return float(raw.replace(",", "."))


def parse_quick_add(text: str) -> tuple[float | None, str | None, str]:
    """Parse "2 latte", "500 g farina", "farina 1,5 kg", "uova x6" -> (qty, unit, name).

    Units are returned as typed (normalised later by to_base).
    """
    text = text.strip()
    if m := _TIMES.match(text):
        return float(m.group(2)), None, m.group(1).strip()
    if m := _LEADING.match(text):
        return _to_float(m.group(1)), m.group(2), m.group(3).strip()
    if m := _TRAILING.match(text):
        return _to_float(m.group(2)), m.group(3), m.group(1).strip()
    return None, None, text
