"""Bill categories (utilities, electricity, ...) from words on the invoice. Plain code, no model.

A category is decided in this order: a person's choice > the words on the invoice > the
supplier's name > "Other". Each category belongs to a group so that, for example, electricity,
water and telecom add up to "Utilities".
"""

import re
import unicodedata

# (category, group, keywords). Keywords are matched on accent-free lower-case text as whole
# words or word prefixes, in German, French, Italian and English.
CATEGORIES: list[tuple[str, str, tuple[str, ...]]] = [
    (
        "Electricity",
        "Utilities",
        (
            "strom",
            "electricit",
            "elettricit",
            "kwh",
            "energie",
            "energy",
            "energia",
            "elektrizit",
            "netznutzung",
        ),
    ),
    (
        "Water and heating",
        "Utilities",
        (
            "wasser",
            "heizung",
            "chauffage",
            "riscaldamento",
            "acqua",
            "eau potable",
            "fernwarme",
            "erdgas",
            "gaz naturel",
            "heizol",
            "mazout",
        ),
    ),
    (
        "Telecom",
        "Utilities",
        (
            "telecom",
            "telekom",
            "telefon",
            "telephon",
            "mobile",
            "internet",
            "fibra",
            "fibre",
            "glasfaser",
            "abonnement",
            "roaming",
        ),
    ),
    ("Rent", "Premises", ("miete", "mietzins", "loyer", "affitto", "pigione", "nebenkosten")),
    (
        "Cleaning and facilities",
        "Premises",
        (
            "reinigung",
            "nettoyage",
            "pulizia",
            "pulizie",
            "cleaning",
            "facility",
            "gebaude",
            "hauswart",
            "conciergerie",
            "entretien des locaux",
        ),
    ),
    (
        "Security",
        "Premises",
        (
            "sicherheit",
            "securite",
            "sicurezza",
            "bewachung",
            "surveillance",
            "sorveglianza",
            "alarm",
        ),
    ),
    (
        "Logistics",
        "Operations",
        (
            "transport",
            "fracht",
            "spedition",
            "logistik",
            "logistique",
            "logistica",
            "kurier",
            "courier",
            "coursier",
            "corriere",
            "haulage",
            "freight",
            "shipping",
        ),
    ),
    (
        "Lab supplies",
        "Operations",
        (
            "labor",
            "laborat",
            "reagenz",
            "reactif",
            "reagent",
            "chemie",
            "chimie",
            "chimica",
            "pipett",
            "hplc",
        ),
    ),
    (
        "Equipment and maintenance",
        "Operations",
        (
            "wartung",
            "maintenance",
            "manutenzione",
            "reparatur",
            "reparation",
            "riparazione",
            "automati",
            "maschine",
            "machine",
            "ersatzteil",
            "pieces detachees",
            "lubric",
            "schmier",
            "cutting fluid",
            "cuttingfluid",
            "gear oil",
            "gearoil",
            "nitrogen",
            "stickstoff",
            "threadlocker",
        ),
    ),
    (
        "IT and software",
        "Operations",
        (
            "software",
            "lizenz",
            "licence",
            "license",
            "cloud",
            "hosting",
            "server",
            "informatik",
            "informatique",
            "informatica",
            "saas",
        ),
    ),
    (
        "Office supplies",
        "Operations",
        (
            "buromaterial",
            "fournitures de bureau",
            "cancelleria",
            "papier",
            "toner",
            "druckerpatrone",
        ),
    ),
    (
        "Vehicles",
        "Operations",
        (
            "fahrzeug",
            "vehicule",
            "veicolo",
            "vehicle",
            "pneu",
            "reifen",
            "pneumatic",
            "leasing",
            "garage",
            "carburant",
            "treibstoff",
        ),
    ),
    (
        "Marketing and print",
        "Services",
        (
            "graphic",
            "grafik",
            "graphique",
            "grafica",
            "typesetting",
            "satz und druck",
            "druckerei",
            "impression",
            "stampa",
            "brochure",
            "manual",
            "manuale",
            "handbuch",
            "werbung",
            "publicite",
            "pubblicita",
        ),
    ),
    (
        "Professional services",
        "Services",
        (
            "revision",
            "audit",
            "beratung",
            "conseil",
            "consulenza",
            "treuhand",
            "fiduciaire",
            "fiduciaria",
            "rechtsanwalt",
            "avocat",
            "avvocato",
            "notar",
            "honorar",
            "honoraires",
            "onorario",
        ),
    ),
    (
        "Staffing",
        "Services",
        (
            "personal",
            "temporar",
            "interim",
            "risorse umane",
            "personalverleih",
            "recrutement",
            "staffing",
        ),
    ),
    (
        "Insurance",
        "Services",
        ("versicherung", "assurance", "assicurazione", "pramie", "prime d'assurance", "premio"),
    ),
    (
        "Catering",
        "Services",
        ("catering", "verpflegung", "restaurant", "traiteur", "ristorazione", "kantine"),
    ),
]
OTHER = ("Other", "Other")
NAMES = [c[0] for c in CATEGORIES] + [OTHER[0]]
GROUP = {c[0]: c[1] for c in CATEGORIES} | {OTHER[0]: OTHER[1]}


def _plain(text: str) -> str:
    text = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in text if not unicodedata.combining(ch)).lower()


def _pattern(word: str) -> str:
    # OCR often drops spaces ("Deepcleaningofhall"), so long words match anywhere;
    # short ones must start a word ("gas" must not match "Gasse").
    return re.escape(word) if len(word) >= 7 else r"(?<![a-z])" + re.escape(word)


def scores(text: str) -> dict[str, int]:
    """How many keyword hits each category gets in the text."""
    plain = _plain(text or "")
    out: dict[str, int] = {}
    for name, _group, words in CATEGORIES:
        n = sum(len(re.findall(_pattern(w), plain)) for w in words)
        if n:
            out[name] = n
    return out


def categorise(text: str, supplier_name: str | None = None) -> dict:
    """The best category for an invoice, the words that decided it, and where they were found.

    The supplier's name counts three times as much as the invoice text: a courier's invoice
    says "Transport" on every line, but so does a machine supplier's delivery note.
    """
    by_text, by_name = scores(text or ""), scores(supplier_name or "")
    total = {k: by_text.get(k, 0) + 3 * by_name.get(k, 0) for k in set(by_text) | set(by_name)}
    if not total:
        return {"category": OTHER[0], "group": OTHER[1], "source": "none", "matched": []}
    best = max(total, key=lambda k: (total[k], -NAMES.index(k)))
    source = "supplier name" if by_name.get(best, 0) * 3 >= by_text.get(best, 0) else "invoice text"
    plain = _plain(f"{text or ''} {supplier_name or ''}")
    words = next(c[2] for c in CATEGORIES if c[0] == best)
    matched = sorted({w for w in words if re.search(_pattern(w), plain)})
    return {"category": best, "group": GROUP[best], "source": source, "matched": matched}
