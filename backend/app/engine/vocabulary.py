"""Static vocabularies: units, attributes (with synonyms), regions, currencies.

Everything here is data; the extraction / normalisation logic lives elsewhere.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

# ---------------------------------------------------------------------------
# Units
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class UnitDef:
    canonical: str  # canonical unit of the dimension (value is converted to it)
    dimension: str
    factor: float  # multiply a value in this unit by factor -> canonical unit


def _u(canonical: str, dimension: str, factor: float = 1.0) -> UnitDef:
    return UnitDef(canonical, dimension, factor)


# Case-sensitive tokens (abbreviations / symbols). Longest-first matching is applied.
UNITS_CASE_SENSITIVE: dict[str, UnitDef] = {
    # mass (canonical kg)
    "kg": _u("kg", "mass"), "g": _u("kg", "mass", 1e-3), "mg": _u("kg", "mass", 1e-6),
    "t": _u("kg", "mass", 1000.0), "lb": _u("kg", "mass", 0.45359237),
    "lbs": _u("kg", "mass", 0.45359237), "oz": _u("kg", "mass", 0.028349523125),
    # length (canonical m)
    "mm": _u("m", "length", 1e-3), "cm": _u("m", "length", 1e-2), "m": _u("m", "length"),
    "km": _u("m", "length", 1000.0), "in.": _u("m", "length", 0.0254),
    "″": _u("m", "length", 0.0254), '"': _u("m", "length", 0.0254),
    "ft": _u("m", "length", 0.3048), "mi": _u("m", "length", 1609.344),
    # volume (canonical L); US/imperial gallons and fl oz are ambiguous -> own unit
    "ml": _u("L", "volume", 1e-3), "mL": _u("L", "volume", 1e-3), "cl": _u("L", "volume", 1e-2),
    "l": _u("L", "volume"), "L": _u("L", "volume"), "m³": _u("L", "volume", 1000.0),
    "gal": _u("gal", "volume_gallon"), "fl oz": _u("fl oz", "volume_fluid_ounce"),
    # data size (canonical B). SI prefixes are decimal, IEC prefixes binary.
    "B": _u("B", "data"), "kB": _u("B", "data", 1e3), "KB": _u("B", "data", 1e3),
    "MB": _u("B", "data", 1e6), "GB": _u("B", "data", 1e9), "TB": _u("B", "data", 1e12),
    "PB": _u("B", "data", 1e15), "KiB": _u("B", "data", 1024.0),
    "MiB": _u("B", "data", 1024.0**2), "GiB": _u("B", "data", 1024.0**3),
    "TiB": _u("B", "data", 1024.0**4),
    "kbps": _u("bit/s", "data_rate", 1e3), "Kbps": _u("bit/s", "data_rate", 1e3),
    "Mbps": _u("bit/s", "data_rate", 1e6), "Gbps": _u("bit/s", "data_rate", 1e9),
    "bps": _u("bit/s", "data_rate"),
    # duration (canonical s); months/years are calendar units (canonical month)
    "ms": _u("s", "duration", 1e-3), "s": _u("s", "duration"), "sec": _u("s", "duration"),
    "min": _u("s", "duration", 60.0), "h": _u("s", "duration", 3600.0),
    "hr": _u("s", "duration", 3600.0), "hrs": _u("s", "duration", 3600.0),
    "yr": _u("month", "duration_calendar", 12.0), "yrs": _u("month", "duration_calendar", 12.0),
    # electric charge vs energy: NOT inter-convertible (needs voltage)
    "mAh": _u("mAh", "charge"), "Ah": _u("mAh", "charge", 1000.0),
    "Wh": _u("Wh", "energy"), "kWh": _u("Wh", "energy", 1000.0), "mWh": _u("Wh", "energy", 1e-3),
    # power / frequency / speed
    "W": _u("W", "power"), "kW": _u("W", "power", 1000.0), "mW": _u("W", "power", 1e-3),
    "hp": _u("hp", "power_hp"),
    "Hz": _u("Hz", "frequency"), "kHz": _u("Hz", "frequency", 1e3),
    "MHz": _u("Hz", "frequency", 1e6), "GHz": _u("Hz", "frequency", 1e9),
    "km/h": _u("km/h", "speed"), "kph": _u("km/h", "speed"),
    "mph": _u("km/h", "speed", 1.609344), "m/s": _u("km/h", "speed", 3.6),
    # ratios
    "%": _u("%", "percentage"), "pp": _u("pp", "percentage_points"),
    "MP": _u("MP", "pixels"),
}

# Case-insensitive word units.
UNITS_WORDS: dict[str, UnitDef] = {
    "kilograms": _u("kg", "mass"), "kilogram": _u("kg", "mass"), "kilos": _u("kg", "mass"),
    "kilo": _u("kg", "mass"), "grams": _u("kg", "mass", 1e-3), "gram": _u("kg", "mass", 1e-3),
    "milligrams": _u("kg", "mass", 1e-6), "tonnes": _u("kg", "mass", 1000.0),
    "tonne": _u("kg", "mass", 1000.0), "metric tons": _u("kg", "mass", 1000.0),
    "metric ton": _u("kg", "mass", 1000.0), "pounds": _u("kg", "mass", 0.45359237),
    "pound": _u("kg", "mass", 0.45359237), "ounces": _u("kg", "mass", 0.028349523125),
    "ounce": _u("kg", "mass", 0.028349523125),
    # "ton(s)" is ambiguous (short / long / metric) -> own unit, not converted.
    "tons": _u("ton", "mass_ton"), "ton": _u("ton", "mass_ton"),
    "millimeters": _u("m", "length", 1e-3), "millimetres": _u("m", "length", 1e-3),
    "centimeters": _u("m", "length", 1e-2), "centimetres": _u("m", "length", 1e-2),
    "meters": _u("m", "length"), "metres": _u("m", "length"), "meter": _u("m", "length"),
    "metre": _u("m", "length"), "kilometers": _u("m", "length", 1000.0),
    "kilometres": _u("m", "length", 1000.0), "inches": _u("m", "length", 0.0254),
    "inch": _u("m", "length", 0.0254), "feet": _u("m", "length", 0.3048),
    "foot": _u("m", "length", 0.3048), "miles": _u("m", "length", 1609.344),
    "mile": _u("m", "length", 1609.344),
    "liters": _u("L", "volume"), "litres": _u("L", "volume"), "liter": _u("L", "volume"),
    "litre": _u("L", "volume"), "milliliters": _u("L", "volume", 1e-3),
    "millilitres": _u("L", "volume", 1e-3), "gallons": _u("gal", "volume_gallon"),
    "gallon": _u("gal", "volume_gallon"),
    "bytes": _u("B", "data"), "kilobytes": _u("B", "data", 1e3), "megabytes": _u("B", "data", 1e6),
    "gigabytes": _u("B", "data", 1e9), "terabytes": _u("B", "data", 1e12),
    "seconds": _u("s", "duration"), "second": _u("s", "duration"),
    "minutes": _u("s", "duration", 60.0), "minute": _u("s", "duration", 60.0),
    "mins": _u("s", "duration", 60.0), "hours": _u("s", "duration", 3600.0),
    "hour": _u("s", "duration", 3600.0), "days": _u("s", "duration", 86400.0),
    "day": _u("s", "duration", 86400.0), "weeks": _u("s", "duration", 604800.0),
    "week": _u("s", "duration", 604800.0),
    "months": _u("month", "duration_calendar"), "month": _u("month", "duration_calendar"),
    "years": _u("month", "duration_calendar", 12.0), "year": _u("month", "duration_calendar", 12.0),
    "watts": _u("W", "power"), "watt": _u("W", "power"), "kilowatts": _u("W", "power", 1000.0),
    "horsepower": _u("hp", "power_hp"),
    "percent": _u("%", "percentage"), "per cent": _u("%", "percentage"),
    "percentage points": _u("pp", "percentage_points"),
    "percentage point": _u("pp", "percentage_points"),
    "megapixels": _u("MP", "pixels"), "megapixel": _u("MP", "pixels"),
}

# Display units used in human-readable comparison text.
DIMENSION_LABELS: dict[str, str] = {
    "charge": "electric charge (mAh)",
    "energy": "energy (Wh)",
}

# ---------------------------------------------------------------------------
# Currencies (never converted)
# ---------------------------------------------------------------------------

CURRENCY_PREFIXES: dict[str, str] = {
    "US$": "USD", "C$": "CAD", "CA$": "CAD", "A$": "AUD", "AU$": "AUD", "NZ$": "NZD",
    "HK$": "HKD", "S$": "SGD", "R$": "BRL", "$": "$", "€": "EUR", "£": "GBP",
    "₹": "INR", "¥": "¥", "₩": "KRW", "CHF": "CHF",
    "USD": "USD", "EUR": "EUR", "GBP": "GBP", "JPY": "JPY", "CNY": "CNY", "INR": "INR",
    "CAD": "CAD", "AUD": "AUD", "KRW": "KRW", "BRL": "BRL", "SEK": "SEK", "NOK": "NOK",
    "DKK": "DKK", "PLN": "PLN", "MXN": "MXN", "SGD": "SGD", "HKD": "HKD", "NZD": "NZD",
}
CURRENCY_SUFFIXES: dict[str, str] = {
    "USD": "USD", "EUR": "EUR", "GBP": "GBP", "JPY": "JPY", "CNY": "CNY", "INR": "INR",
    "CAD": "CAD", "AUD": "AUD", "CHF": "CHF", "KRW": "KRW", "BRL": "BRL", "SEK": "SEK",
    "NOK": "NOK", "DKK": "DKK", "PLN": "PLN", "MXN": "MXN", "SGD": "SGD", "HKD": "HKD",
    "NZD": "NZD", "euros": "EUR", "euro": "EUR", "yen": "JPY", "yuan": "CNY",
    "rupees": "INR", "US dollars": "USD", "dollars": "$", "dollar": "$",
    "€": "EUR",
}
#: Symbols that do not identify a single currency.
AMBIGUOUS_CURRENCIES: dict[str, tuple[str, ...]] = {
    "$": ("USD", "CAD", "AUD", "NZD", "HKD", "SGD", "MXN"),
    "¥": ("JPY", "CNY"),
}

# ---------------------------------------------------------------------------
# Regions (geography context)
# ---------------------------------------------------------------------------

#: Countries and multi-country regions (matched case-insensitively).
REGIONS: dict[str, str] = {
    "united states": "US", "united states of america": "US", "usa": "US", "u.s.a.": "US",
    "u.s.": "US", "us": "US", "america": "US",
    "european union": "EU", "eu": "EU", "europe": "Europe", "eurozone": "Eurozone",
    "united kingdom": "UK", "uk": "UK", "u.k.": "UK", "britain": "UK", "great britain": "UK",
    "england": "England", "scotland": "Scotland", "wales": "Wales",
    "northern ireland": "Northern Ireland",
    "germany": "Germany", "france": "France", "italy": "Italy",
    "spain": "Spain", "netherlands": "Netherlands", "japan": "Japan", "china": "China",
    "india": "India", "canada": "Canada", "australia": "Australia", "brazil": "Brazil",
    "mexico": "Mexico", "south korea": "South Korea", "korea": "South Korea",
    "ireland": "Ireland", "belgium": "Belgium", "switzerland": "Switzerland",
    "austria": "Austria", "portugal": "Portugal", "sweden": "Sweden", "norway": "Norway",
    "denmark": "Denmark", "finland": "Finland", "poland": "Poland", "russia": "Russia",
    "turkey": "Turkey", "israel": "Israel", "saudi arabia": "Saudi Arabia",
    "united arab emirates": "UAE", "uae": "UAE", "taiwan": "Taiwan", "indonesia": "Indonesia",
    "thailand": "Thailand", "vietnam": "Vietnam", "philippines": "Philippines",
    "malaysia": "Malaysia", "singapore": "Singapore", "hong kong": "Hong Kong",
    "new zealand": "New Zealand", "south africa": "South Africa", "nigeria": "Nigeria",
    "egypt": "Egypt", "argentina": "Argentina", "chile": "Chile", "colombia": "Colombia",
    "north america": "North America", "latin america": "Latin America", "asia": "Asia",
    "asia pacific": "APAC", "apac": "APAC", "emea": "EMEA", "africa": "Africa",
    "middle east": "Middle East", "worldwide": "Global", "globally": "Global",
    "global": "Global",
}
#: US states (+ D.C.) and major world cities, matched CASE-SENSITIVELY in their written
#: form so ordinary words are never read as places. Names that are ambiguous between
#: levels are deliberately absent ("Georgia": state or country; bare "Washington": state
#: or the capital) -- an unrecognised place stays unknown rather than guessed.
US_STATES: tuple[str, ...] = (
    "Alabama", "Alaska", "Arizona", "Arkansas", "California", "Colorado", "Connecticut",
    "Delaware", "Florida", "Hawaii", "Idaho", "Illinois", "Indiana", "Iowa", "Kansas",
    "Kentucky", "Louisiana", "Maine", "Maryland", "Massachusetts", "Michigan", "Minnesota",
    "Mississippi", "Missouri", "Montana", "Nebraska", "Nevada", "New Hampshire",
    "New Jersey", "New Mexico", "New York State", "North Carolina", "North Dakota", "Ohio",
    "Oklahoma", "Oregon", "Pennsylvania", "Rhode Island", "South Carolina", "South Dakota",
    "Tennessee", "Texas", "Utah", "Vermont", "Virginia", "Washington State", "West Virginia",
    "Wisconsin", "Wyoming",
)
#: written form -> (canonical name, country)
CITIES: dict[str, tuple[str, str]] = {
    "New York City": ("New York City", "US"), "NYC": ("New York City", "US"),
    "Los Angeles": ("Los Angeles", "US"), "San Francisco": ("San Francisco", "US"),
    "Chicago": ("Chicago", "US"), "Houston": ("Houston", "US"), "Dallas": ("Dallas", "US"),
    "Austin": ("Austin", "US"), "Seattle": ("Seattle", "US"), "Boston": ("Boston", "US"),
    "Miami": ("Miami", "US"), "Atlanta": ("Atlanta", "US"), "Denver": ("Denver", "US"),
    "Washington, D.C.": ("Washington, D.C.", "US"), "Washington D.C.": ("Washington, D.C.", "US"),
    "Washington DC": ("Washington, D.C.", "US"),
    "London": ("London", "UK"), "Manchester": ("Manchester", "UK"),
    "Edinburgh": ("Edinburgh", "UK"), "Paris": ("Paris", "France"),
    "Berlin": ("Berlin", "Germany"), "Munich": ("Munich", "Germany"),
    "Frankfurt": ("Frankfurt", "Germany"), "Hamburg": ("Hamburg", "Germany"),
    "Madrid": ("Madrid", "Spain"), "Barcelona": ("Barcelona", "Spain"),
    "Rome": ("Rome", "Italy"), "Milan": ("Milan", "Italy"),
    "Amsterdam": ("Amsterdam", "Netherlands"), "Brussels": ("Brussels", "Belgium"),
    "Zurich": ("Zurich", "Switzerland"), "Vienna": ("Vienna", "Austria"),
    "Stockholm": ("Stockholm", "Sweden"), "Dublin": ("Dublin", "Ireland"),
    "Lisbon": ("Lisbon", "Portugal"), "Warsaw": ("Warsaw", "Poland"),
    "Moscow": ("Moscow", "Russia"), "Istanbul": ("Istanbul", "Turkey"),
    "Dubai": ("Dubai", "UAE"), "Tokyo": ("Tokyo", "Japan"), "Osaka": ("Osaka", "Japan"),
    "Beijing": ("Beijing", "China"), "Shanghai": ("Shanghai", "China"),
    "Shenzhen": ("Shenzhen", "China"), "Seoul": ("Seoul", "South Korea"),
    "Mumbai": ("Mumbai", "India"), "New Delhi": ("New Delhi", "India"),
    "Delhi": ("Delhi", "India"), "Bangalore": ("Bangalore", "India"),
    "Bengaluru": ("Bangalore", "India"), "Sydney": ("Sydney", "Australia"),
    "Melbourne": ("Melbourne", "Australia"), "Toronto": ("Toronto", "Canada"),
    "Vancouver": ("Vancouver", "Canada"), "Montreal": ("Montreal", "Canada"),
    "Mexico City": ("Mexico City", "Mexico"), "São Paulo": ("São Paulo", "Brazil"),
    "Sao Paulo": ("São Paulo", "Brazil"), "Buenos Aires": ("Buenos Aires", "Argentina"),
    "Johannesburg": ("Johannesburg", "South Africa"), "Cairo": ("Cairo", "Egypt"),
    "Lagos": ("Lagos", "Nigeria"), "Bangkok": ("Bangkok", "Thailand"),
    "Jakarta": ("Jakarta", "Indonesia"), "Taipei": ("Taipei", "Taiwan"),
}
#: Written state/city forms -> canonical (case-sensitive vocabulary).
PLACES_CASE_SENSITIVE: dict[str, str] = {
    **{s: s.removesuffix(" State") for s in US_STATES},
    **{k: v[0] for k, v in CITIES.items()},
    "New York": "New York",  # city or state: kept as its own label, never "US"
}

_SUPRANATIONAL = {"EU", "Europe", "Eurozone", "North America", "Latin America", "Asia",
                  "APAC", "EMEA", "Africa", "Middle East"}
_SUBNATIONAL_UK = {"England", "Scotland", "Wales", "Northern Ireland"}
_STATE_NAMES = frozenset(s.removesuffix(" State") for s in US_STATES)


def region_level(canonical: str) -> tuple[str, str | None]:
    """``(level, parent)`` of a canonical region: global | supranational | country |
    state | city (or ``unknown`` for free text that is not in the vocabulary)."""
    if canonical == "Global":
        return "global", None
    if canonical in _SUPRANATIONAL:
        return "supranational", None
    if canonical in _SUBNATIONAL_UK:
        return "state", "UK"
    if canonical in _STATE_NAMES:
        return "state", "US"
    for name, country in CITIES.values():
        if canonical == name:
            return "city", country
    if canonical in set(REGIONS.values()):
        return "country", None
    return "unknown", None


REGION_ADJECTIVES: dict[str, str] = {
    "us": "US", "u.s.": "US", "american": "US", "eu": "EU", "european": "Europe",
    "uk": "UK", "british": "UK", "german": "Germany", "french": "France", "japanese": "Japan",
    "chinese": "China", "indian": "India", "canadian": "Canada", "australian": "Australia",
    "korean": "South Korea", "brazilian": "Brazil", "mexican": "Mexico", "spanish": "Spain",
    "italian": "Italy", "dutch": "Netherlands", "swiss": "Switzerland",
    "californian": "California",
    "global": "Global", "worldwide": "Global", "international": "Global",
}

# ---------------------------------------------------------------------------
# Attributes
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class AttributeDef:
    name: str
    label: str
    value_type: str = "number"  # number | date | boolean | text
    nouns: tuple[str, ...] = ()  # noun phrases naming the attribute (left/right of value)
    verbs: tuple[str, ...] = ()  # verb cues directly preceding the value
    right_nouns: tuple[str, ...] = ()  # nouns that may FOLLOW the value ("5,000 mAh battery")
    dimensions: tuple[str, ...] = ()  # expected unit dimensions (empty = any)
    #: noun/verb phrase -> measure_basis context implied by that synonym
    basis: dict[str, str] = field(default_factory=dict)


ATTRIBUTES: tuple[AttributeDef, ...] = (
    AttributeDef(
        "weight", "weight",
        nouns=("weight", "mass", "net weight", "product weight", "shipping weight",
               "package weight", "packaged weight", "gross weight", "boxed weight",
               "weight without packaging", "unit weight"),
        verbs=("weighs in at", "weighs", "weighing", "weigh", "weighed", "tips the scales at"),
        dimensions=("mass",),
        basis={"net weight": "product", "product weight": "product", "unit weight": "product",
               "weight without packaging": "product", "shipping weight": "shipping",
               "package weight": "package", "packaged weight": "package",
               "boxed weight": "package", "gross weight": "gross"},
    ),
    AttributeDef(
        "price", "price",
        nouns=("retail price", "list price", "msrp", "rrp", "starting price", "sale price",
               "discounted price", "launch price", "price tag", "pricing", "price", "cost"),
        verbs=("is priced at", "priced at", "retails for", "retails at", "sells for",
               "sold for", "sells at", "is on sale for", "on sale for", "starts at",
               "start at", "starts from", "start from", "starting at", "costs", "cost", "is available for", "available for",
               "launched at", "launches at", "debuted at", "charges", "charged"),
        dimensions=("currency",),
        basis={"sale price": "sale", "discounted price": "sale", "on sale for": "sale",
               "is on sale for": "sale", "list price": "list", "msrp": "list", "rrp": "list"},
    ),
    AttributeDef(
        "battery_capacity", "battery capacity",
        nouns=("battery capacity", "battery size", "battery pack", "rated capacity",
               "cell capacity", "battery"),
        right_nouns=("battery", "battery pack", "cell"),
        dimensions=("charge", "energy"),
    ),
    AttributeDef(
        "battery_life", "battery life",
        nouns=("battery life", "battery runtime", "runtime", "playback time"),
        verbs=("lasts up to", "lasts", "runs for"),
        right_nouns=("of battery life", "battery life", "of playback", "of runtime"),
        dimensions=("duration",),
    ),
    AttributeDef(
        "release_date", "release date", value_type="date",
        nouns=("release date", "launch date", "availability date", "on-sale date",
               "date of release", "launch", "release", "launched", "released"),
        verbs=("was officially released", "was released", "were released", "released",
               "was launched", "were launched", "launched", "launches", "will launch",
               "will be released", "was introduced", "introduced", "debuted", "debuts",
               "went on sale", "goes on sale", "will go on sale", "was unveiled", "unveiled",
               "became available", "hit the market", "hit shelves", "is available from",
               "available from", "available since", "shipped"),
    ),
    AttributeDef(
        "founding_date", "founding date", value_type="date",
        nouns=("founding date", "year founded", "founded", "established", "incorporated"),
        verbs=("was founded", "founded", "was established", "established",
               "was incorporated", "incorporated"),
    ),
    AttributeDef(
        "dimensions", "dimensions",
        nouns=("overall dimensions", "dimensions", "measurements", "size (w x h x d)"),
        verbs=("measures",),
        dimensions=("length",),
    ),
    AttributeDef("height", "height", nouns=("height",), right_nouns=("tall", "high"),
                 dimensions=("length",)),
    AttributeDef("width", "width", nouns=("width",), right_nouns=("wide",),
                 dimensions=("length",)),
    AttributeDef("depth", "depth", nouns=("depth",), right_nouns=("deep",),
                 dimensions=("length",)),
    AttributeDef("thickness", "thickness", nouns=("thickness",),
                 right_nouns=("thick", "thin"), dimensions=("length",)),
    AttributeDef("length", "length", nouns=("length",), right_nouns=("long",),
                 dimensions=("length",)),
    AttributeDef(
        "screen_size", "screen size",
        nouns=("screen size", "display size", "screen diagonal", "display", "screen"),
        right_nouns=("display", "screen", "touchscreen", "touch screen", "panel", "monitor"),
        dimensions=("length",),
    ),
    AttributeDef("storage", "storage",
                 nouns=("internal storage", "storage capacity", "storage", "ssd"),
                 right_nouns=("of storage", "of internal storage", "storage", "ssd",
                              "of flash storage"),
                 dimensions=("data",)),
    AttributeDef("memory", "memory", nouns=("ram", "memory", "system memory"),
                 right_nouns=("of ram", "ram", "of memory", "memory"), dimensions=("data",)),
    AttributeDef("refresh_rate", "refresh rate", nouns=("refresh rate",),
                 right_nouns=("refresh rate",), dimensions=("frequency",)),
    AttributeDef("clock_speed", "clock speed",
                 nouns=("clock speed", "processor speed", "cpu speed"),
                 dimensions=("frequency",)),
    AttributeDef("charging_power", "charging power",
                 nouns=("charging power", "charging speed", "fast charging", "charging"),
                 right_nouns=("fast charging", "charging", "wired charging"),
                 dimensions=("power",)),
    AttributeDef("power_output", "power output",
                 nouns=("power output", "rated power", "output power", "wattage", "power"),
                 dimensions=("power", "power_hp")),
    AttributeDef("range", "range", nouns=("driving range", "electric range", "range"),
                 right_nouns=("of range", "range"), dimensions=("length",)),
    AttributeDef("top_speed", "top speed", nouns=("top speed", "maximum speed", "max speed"),
                 dimensions=("speed",)),
    AttributeDef("camera_resolution", "camera resolution",
                 nouns=("camera resolution", "main camera", "camera"),
                 right_nouns=("camera", "main camera", "sensor"), dimensions=("pixels",)),
    AttributeDef("warranty", "warranty", nouns=("warranty period", "warranty"),
                 right_nouns=("warranty",), dimensions=("duration", "duration_calendar")),
    AttributeDef("capacity", "capacity", nouns=("capacity", "volume", "tank capacity"),
                 dimensions=("volume", "volume_gallon")),
    AttributeDef(
        "population", "population",
        nouns=("population", "number of inhabitants", "number of residents", "inhabitants"),
        verbs=("is home to", "was home to", "has a population of", "had a population of"),
        right_nouns=("residents", "inhabitants", "citizens", "people"),
        dimensions=("count",),
    ),
    AttributeDef(
        "employee_count", "employee count",
        nouns=("number of employees", "employee count", "headcount", "workforce", "employees",
               "staff"),
        verbs=("employs", "employed"),
        right_nouns=("employees", "staff", "workers", "people"),
        dimensions=("count",),
    ),
    AttributeDef(
        "units_sold", "units sold",
        nouns=("units sold", "unit sales", "sales volume", "unit shipments"),
        right_nouns=("units sold", "copies sold", "unit sales"),
        dimensions=("count",),
    ),
    AttributeDef(
        "revenue", "revenue",
        nouns=("annual revenue", "quarterly revenue", "total revenue", "net sales", "revenues",
               "revenue", "turnover", "sales"),
        verbs=("generated", "reported revenue of", "posted revenue of", "earned", "brought in"),
        right_nouns=("in revenue", "of revenue", "in revenues", "in sales", "in annual revenue",
                     "revenue"),
        dimensions=("currency",),
        basis={"annual revenue": "annual", "quarterly revenue": "quarterly"},
    ),
    AttributeDef("net_income", "net income",
                 nouns=("net income", "net profit", "profit", "earnings"),
                 right_nouns=("in net income", "in profit", "of net income", "net income"),
                 dimensions=("currency",)),
    AttributeDef("market_share", "market share",
                 nouns=("market share", "share of the market"),
                 right_nouns=("market share", "of the market", "share of the market"),
                 dimensions=("percentage",)),
    AttributeDef("unemployment_rate", "unemployment rate",
                 nouns=("unemployment rate", "unemployment"), dimensions=("percentage",)),
    AttributeDef("inflation_rate", "inflation rate", nouns=("inflation rate", "inflation"),
                 dimensions=("percentage",)),
    AttributeDef("interest_rate", "interest rate", nouns=("interest rate",),
                 dimensions=("percentage",)),
    AttributeDef("growth_rate", "growth rate",
                 nouns=("growth rate", "annual growth", "growth"),
                 right_nouns=("growth",), dimensions=("percentage",)),
    AttributeDef("efficiency", "efficiency", nouns=("efficiency",),
                 dimensions=("percentage",)),
    # text attributes
    AttributeDef("headquarters", "headquarters", value_type="text",
                 nouns=("headquarters", "head office", "hq", "head-office"),
                 verbs=("is headquartered in", "headquartered in", "is based in", "based in")),
    AttributeDef("ceo", "CEO", value_type="text",
                 nouns=("chief executive officer", "chief executive", "ceo")),
    AttributeDef("processor", "processor", value_type="text",
                 nouns=("processor", "chipset", "cpu", "chip"),
                 verbs=("is powered by", "powered by")),
    AttributeDef("operating_system", "operating system", value_type="text",
                 nouns=("operating system", "os")),
    AttributeDef("manufacturer", "manufacturer", value_type="text",
                 nouns=("manufacturer", "maker"), verbs=("is made by", "is manufactured by")),
)

ATTRIBUTES_BY_NAME: dict[str, AttributeDef] = {a.name: a for a in ATTRIBUTES}

#: Units implying an attribute when no other cue is present (lower confidence).
UNIT_IMPLIED_ATTRIBUTE: dict[str, str] = {"charge": "battery_capacity"}

#: Measure bases that denote a *different quantity* from the unmarked default; an
#: explicit marked basis vs an unstated basis is treated as a context difference.
MARKED_BASES: frozenset[str] = frozenset(
    {"shipping", "package", "gross", "sale", "quarterly", "refurbished"}
)

# ---------------------------------------------------------------------------
# Words used for subject resolution
# ---------------------------------------------------------------------------

PRONOUNS: frozenset[str] = frozenset(
    {"it", "its", "it's", "this", "that", "they", "their", "these", "those", "he", "she",
     "his", "her", "which", "who", "we", "our"}
)
#: Observers that report on the subject rather than being the subject
#: ("Reviewers measured a battery life of ...").
OBSERVER_WORDS: frozenset[str] = frozenset(
    {"reviewers", "reviewer", "testers", "tester", "analysts", "analyst", "users", "user",
     "owners", "owner", "critics", "experts", "researchers", "buyers", "customers", "sources",
     "reports", "tests", "measurements", "we", "i", "you", "editors", "staff", "lab", "labs",
     "benchmarks", "figures", "estimates", "officials", "data", "statistics", "census"}
)
GENERIC_SUBJECT_HEADS: frozenset[str] = frozenset(
    {"device", "product", "phone", "smartphone", "laptop", "tablet", "model", "unit",
     "company", "firm", "business", "organisation", "organization", "city", "town", "country",
     "region", "vehicle", "car", "system", "camera", "speaker", "headphones", "machine",
     "handset", "notebook", "computer", "item", "gadget", "appliance", "brand", "manufacturer",
     "maker", "startup", "corporation", "group", "drone", "console", "watch", "monitor", "tv",
     "television", "bike", "scooter", "robot", "it", "one", "new", "latest", "base",
     "standard", "flagship", "app", "service", "platform", "software", "municipality",
     "state", "nation", "province"}
)
GENERIC_HEADINGS: frozenset[str] = frozenset(
    {"specifications", "specification", "specs", "spec", "tech specs", "technical data",
     "technical specifications", "overview", "details", "key facts", "facts", "features",
     "pricing", "prices", "price", "summary", "data", "at a glance", "statistics", "stats",
     "highlights", "product details", "general", "about", "introduction", "background",
     "key figures", "figures", "availability", "dimensions", "hardware", "battery", "display",
     "company profile", "profile", "demographics", "economy", "financials", "results"}
)
LEGAL_SUFFIXES: frozenset[str] = frozenset(
    {"inc", "incorporated", "ltd", "limited", "llc", "llp", "corp", "corporation", "co",
     "company", "gmbh", "plc", "sa", "ag", "nv", "bv", "srl", "spa", "pty", "oy", "ab", "kk",
     "pte"}
)
DETERMINERS: frozenset[str] = frozenset({"the", "a", "an", "new", "all-new"})

#: Hedging markers: a sentence containing one is extracted with status needs_review.
HEDGE_PATTERN = re.compile(
    # "may" is matched case-sensitively and away from digits so the month "May" is not a hedge
    r"(?<![\d\w])may(?![\w])(?!\s+\d)|"
    r"\b(?i:might|could|reportedly|rumou?red|allegedly|is said to|are said to|"
    r"expected to|is expected|are expected|unconfirmed|speculat\w*|would|if)\b"
)
NEGATION_PATTERN = re.compile(
    r"\b(?:not|never|no longer|isn't|wasn't|doesn't|don't|didn't|aren't|weren't)\b",
    re.IGNORECASE,
)

BOOLEAN_TRUE: frozenset[str] = frozenset(
    {"yes", "true", "supported", "included", "available", "y", "✓", "✔", "present"}
)
BOOLEAN_FALSE: frozenset[str] = frozenset(
    {"no", "false", "not supported", "unsupported", "not included", "not available",
     "none", "n", "✗", "✘", "absent"}
)

#: Known text synonyms for conservative text equality.
TEXT_SYNONYMS: dict[str, str] = {
    "united states": "us", "usa": "us", "u s": "us", "u s a": "us", "united kingdom": "uk",
    "great britain": "uk", "nyc": "new york city", "new york ny": "new york city",
    "sf": "san francisco", "la": "los angeles",
}
