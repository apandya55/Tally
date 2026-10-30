"""
Synthetic data generator for Tally form images.
Sample records use fictional names, 555-01xx phone numbers, and 00xxx ZIP codes.
Never use real personal information.
"""

import random

# Name lists for the fake samples.
FIRST_NAMES = [
    "Amos",
    "Betha",
    "Calvo",
    "Desta",
    "Efram",
    "Flori",
    "Gunta",
    "Havel",
    "Imara",
    "Joran",
    "Kessa",
    "Lofton",
    "Maren",
    "Nesta",
    "Obrin",
    "Prela",
    "Quint",
    "Ravel",
    "Senta",
    "Toval",
    "Unna",
    "Vexor",
    "Winta",
    "Xolla",
    "Yaret",
    "Zolma",
]
LAST_NAMES = [
    "Altby",
    "Breck",
    "Colva",
    "Drenn",
    "Estum",
    "Florn",
    "Grast",
    "Hemby",
    "Intor",
    "Jestby",
    "Kalvo",
    "Lemst",
    "Mostby",
    "Nolva",
    "Obtun",
    "Prest",
    "Quolby",
    "Rennst",
    "Solby",
    "Trestby",
    "Ulvorn",
    "Vastby",
    "Wrelm",
    "Xuntby",
    "Yestby",
    "Zorby",
]
STREET_TYPES = ["St", "Ave", "Rd", "Blvd", "Ln", "Dr", "Way", "Pl"]
STREET_NAMES = [
    "Maple",
    "Oak",
    "Pine",
    "Cedar",
    "Elm",
    "Birch",
    "Walnut",
    "Spruce",
    "Main",
    "First",
    "Second",
    "Third",
    "Park",
    "Lake",
    "River",
    "Hill",
]
CITY_ZIPS = {
    "Springfield": "01103",
    "Riverton": "08077",
    "Cedar Falls": "50613",
    "Maple Grove": "55311",
    "Fairview": "07022",
}
CITIES = list(CITY_ZIPS)
EVENT_NAMES = [
    "Saturday Distribution",
    "Mobile Pantry — Northside",
    "Holiday Food Box Pickup",
    "Community Dinner",
    "Winter Coat and Grocery Drive",
]
FREQUENCIES = ["Weekly", "2×/month", "Monthly", "First visit"]


def rng(seed: int | None = None) -> random.Random:
    """Return a seeded random instance."""
    r = random.Random(seed)
    return r


def fake_name(r: random.Random) -> str:
    """Return a clearly fictional full name."""
    return f"{r.choice(FIRST_NAMES)} {r.choice(LAST_NAMES)}"


def fake_phone(r: random.Random) -> str:
    """Return a phone number in the reserved 555-01xx range."""
    suffix = r.randint(0, 99)
    return f"555-01{suffix:02d}"


def fake_zip(r: random.Random) -> str:
    """Return a plausible five-digit ZIP that is clearly synthetic in context."""
    return r.choice(["02139", "10003", "15213", "30303", "60614", "78704", "94103", "97205"])


def fake_address(r: random.Random) -> str:
    """Return an obviously synthetic street address."""
    num = r.randint(100, 9999)
    street = r.choice(STREET_NAMES)
    stype = r.choice(STREET_TYPES)
    return f"{num} {street} {stype}"


def fake_city_state(r: random.Random) -> str:
    return fake_city(r)


def fake_city(r: random.Random) -> str:
    return r.choice(CITIES)


def fake_city_zip(r: random.Random) -> tuple[str, str]:
    city = fake_city(r)
    return city, CITY_ZIPS[city]


def fake_person(r: random.Random) -> tuple[str, str, str]:
    first, last = r.choice(FIRST_NAMES), r.choice(LAST_NAMES)
    return first, last, f"{first} {last}"


def fake_household_consistent(r: random.Random) -> tuple[str, str, str, str]:
    """Return total, adults, children and seniors with consistent counts."""
    total = r.choices([1, 2, 3, 4, 5, 6, 7, 8], weights=[20, 22, 20, 14, 10, 7, 4, 3])[0]
    has_children = total > 1 and r.random() < 0.35
    children = r.randint(1, min(3, total - 1)) if has_children else 0
    adults = total - children
    seniors = r.randint(1, adults) if adults and r.random() < 0.18 else 0
    return str(total), str(adults), str(children), str(seniors)


def fake_yes_no(r: random.Random) -> str:
    return "Y" if r.random() < 0.70 else "N"


def fake_frequency(r: random.Random) -> str:
    return r.choice(FREQUENCIES)


def fake_distance(r: random.Random) -> str:
    return "~5 min drive" if r.random() < 0.08 else f"{r.randint(2, 18)} mi"


def fake_event_name(r: random.Random) -> str:
    return r.choice(EVENT_NAMES)


def fake_date(r: random.Random, fmt: str = "mixed") -> str:
    """Return a date string in various formats."""
    month = r.randint(1, 12)
    day = r.randint(1, 28)
    year = r.choice([24, 25])
    if fmt == "slash_mdy":
        return f"{month}/{day}/{year}"
    elif fmt == "slash_dmy":
        return f"{day}/{month}/{year}"
    elif fmt == "mixed":
        return r.choice(
            [
                f"{month}/{day}/{year}",
                f"{month}-{day}-{year}",
                f"{month}/{day}",
            ]
        )
    return f"{month}/{day}/{year}"


def fake_household_size(r: random.Random) -> str:
    """Return a household size (1–8)."""
    return str(r.choices([1, 2, 3, 4, 5, 6, 7, 8], weights=[5, 10, 15, 15, 10, 8, 5, 2])[0])


def fake_email(r: random.Random) -> str:
    """Fake email using synthetic domain."""
    user = r.choice(FIRST_NAMES).lower() + str(r.randint(10, 99))
    return f"{user}@synth.test"


def fake_checkbox(r: random.Random, true_weight: float = 0.6) -> str:
    """Return 'checked' or 'unchecked'."""
    return "checked" if r.random() < true_weight else "unchecked"


def fake_free_text(r: random.Random) -> str:
    """Return a short synthetic free-text answer."""
    options = [
        "No dietary restrictions",
        "Gluten free",
        "Vegetarian",
        "No pork",
        "Diabetic diet",
        "None",
    ]
    return r.choice(options)


def fake_survey_text(r: random.Random, field_id: str) -> str:
    if field_id == "sv_q6":
        return r.choice(["A neighbor", "Community center", "Flyer at the library", "Case worker"])
    if field_id == "sv_q7":
        return r.choice(["More fresh produce", "Evening pickup hours", "Thank you", "A second distribution day"])
    return fake_free_text(r)


def maybe_blank(r: random.Random, value: str, blank_prob: float = 0.08) -> tuple[str, bool]:
    """Randomly make a field blank."""
    if r.random() < blank_prob:
        return "", True
    return value, False


def maybe_corrected(r: random.Random, value: str, correct_prob: float = 0.05) -> tuple[str, bool]:
    """Return a plausible struck-through value and whether a correction is present."""
    if r.random() >= correct_prob or not value:
        return "", False
    if value.isdigit():
        if len(value) > 1:
            split = r.randrange(len(value) - 1)
            original = value[:split] + value[split + 1] + value[split] + value[split + 2 :]
        else:
            original = str((int(value) + r.choice([3, 5, 7])) % 10)
    else:
        confusions = [("rn", "m"), ("m", "rn"), ("O", "0"), ("0", "O"), ("l", "1"), ("1", "l")]
        choices = [(old, new) for old, new in confusions if old in value]
        if choices:
            old, new = r.choice(choices)
            original = value.replace(old, new, 1)
        else:
            index = r.randrange(len(value))
            replacement = r.choice([char for char in "abcdefghjkmnpqrstuvwxyz" if char.lower() != value[index].lower()])
            original = value[:index] + replacement + value[index + 1 :]
    if original == value or value.startswith(original) or original == value[:-1]:
        original = f"{value}x" if not value.endswith("x") else f"{value}q"
    return original, True
