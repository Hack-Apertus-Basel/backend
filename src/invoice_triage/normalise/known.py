"""Known spellings of vendor names, streets and cities, used only to restore spaces and accents.

Sources: the vendor master, the blacklist and the printed values of the training invoices.
"""

import json
import sqlite3
from functools import lru_cache
from pathlib import Path

import pandas as pd

from invoice_triage.normalise.reconcile import skeleton


@lru_cache(maxsize=1)
def known_spellings(data: str = "data", include_train: bool = True) -> dict[str, dict[str, str]]:
    """include_train=False when scoring on train, so an invoice never sees its own answer."""
    out: dict[str, dict[str, str]] = {"name": {}, "street": {}, "city": {}}

    def add(field, value):
        if value:
            out[field].setdefault(skeleton(value), value)

    con = sqlite3.connect(Path(data) / "elsinore.sqlite")
    for name, street, city in con.execute("SELECT name, street, city FROM vendors"):
        add("name", name), add("street", street), add("city", city)
    for (name,) in con.execute("SELECT name FROM blacklist"):
        add("name", name)
    con.close()
    train = Path(data) / "train.csv"
    if include_train and train.exists():
        for ext in pd.read_csv(train).extraction:
            e = json.loads(ext)
            add("name", e["issuer"]["name"])
            add("street", e["issuer"]["address"]["street"])
            add("city", e["issuer"]["address"]["city"])
    return out
