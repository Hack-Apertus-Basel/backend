"""Shared loaders for the analysis scripts (Part 3 of the playbook). Reads data/ only."""

import json
import math
from pathlib import Path

import pandas as pd

from utils.models import GroundTruth

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
DB = DATA / "elsinore.sqlite"
OUT = ROOT / "docs" / "da"


def wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    """95 % Wilson score interval for k successes out of n."""
    if n == 0:
        return (float("nan"), float("nan"))
    p = k / n
    den = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / den
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / den
    return (max(0.0, centre - half), min(1.0, centre + half))


def fmt_rate(k: int, n: int) -> str:
    lo, hi = wilson(k, n)
    return f"{k}/{n} ({k / n:.0%}, CI {lo:.0%}-{hi:.0%})" if n else "0/0"


def load_train() -> tuple[pd.DataFrame, list[dict]]:
    """train.csv parsed with GroundTruth: a flat table and the raw extraction dicts."""
    raw = pd.read_csv(DATA / "train.csv")
    rows, exts = [], []
    for _, r in raw.iterrows():
        gt = GroundTruth(id=r.id, extraction=json.loads(r.extraction), disposition=r.disposition)
        e = gt.extraction.model_dump(mode="json")
        exts.append(e)
        a = e["issuer"]["address"]
        rows.append(
            {
                "id": gt.id,
                "disposition": gt.disposition.value
                if hasattr(gt.disposition, "value")
                else gt.disposition,
                "number": e["number"],
                "issued_on": e["issued_on"],
                "due_on": e["due_on"],
                "currency": e["currency"],
                "name": e["issuer"]["name"],
                "street": a["street"],
                "house_number": a["house_number"],
                "zip": a["zip"],
                "city": a["city"],
                "country": a["country"],
                "uid": e["issuer"]["uid"],
                "subtotal": e["subtotal"],
                "total": e["total"],
                "iban": e["payment"]["iban"],
                "reference": e["payment"]["reference"],
            }
        )
    return pd.DataFrame(rows), exts
