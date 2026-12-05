"""DA23: does cleaning up scans and photos (issue #23) help RapidOCR and the QR decoder? (train, ground truth)

For every train invoice WITHOUT a text layer, runs RapidOCR and the Swiss QR decoder on
  raw    the 200 DPI render as today,
  pre    preprocess() (perspective, orientation, deskew, no CLAHE),
and checks whether each ground-truth field occurs in the OCR text (same normalisation as DA10).
A stress set turns page 1 of the first --stress invoices by 90/180 degrees and tilts it by +-5 degrees,
then compares raw and pre the same way, and also how much of the OCR text comes out in the reading
order of the upright page ("order": matched characters in sequence / characters read), which is
what the Apertus prompt sees. Results per invoice are cached in data/derived/da23/.
Writes docs/da/23_ocr_preprocess.md.

Run: uv run python -m analysis.23_ocr_preprocess [--limit N] [--stress 60] [--workers 4]
"""

import argparse
import json
import re
from concurrent.futures import ProcessPoolExecutor
from difflib import SequenceMatcher
from pathlib import Path

import pandas as pd

from invoice_triage.cachefile import read_cache, write_cache
from invoice_triage.ingest.preprocess import preprocess
from invoice_triage.ingest.render import render_pages, text_layer
from invoice_triage.ocr.rapid import boxes_to_lines, ocr_page
from invoice_triage.qr.swiss import decode_qr_bill

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
CACHE = DATA / "derived" / "da23"
# 1: first cut (CLAHE always, deskew from 0.3 deg, warp at photo size); 2: CLAHE on low-contrast
# pages, warp keeps resolution, deskew from 1 deg, stricter 180 check; 3: CLAHE off
PRE_VERSION = 3
FIELDS = {
    "number": ("number",),
    "total": ("total",),
    "subtotal": ("subtotal",),
    "issuer name": ("issuer", "name"),
    "issuer UID": ("issuer", "uid"),
    "street": ("issuer", "address", "street"),
    "zip": ("issuer", "address", "zip"),
    "city": ("issuer", "address", "city"),
    "IBAN": ("payment", "iban"),
    "reference": ("payment", "reference"),
}
STRESS = {
    "rot90": lambda im: im.rotate(-90, expand=True),
    "rot180": lambda im: im.rotate(180, expand=True),
    "skew+5": lambda im: im.rotate(5, expand=True, fillcolor="white"),
    "skew-5": lambda im: im.rotate(-5, expand=True, fillcolor="white"),
}


def norm(s: str) -> str:
    return re.sub(r"[\W_]+", "", s.casefold())


def get(d: dict, path: tuple) -> object:
    for k in path:
        d = (d or {}).get(k)
    return d


def seen(v: object, text: str) -> bool:
    if isinstance(v, float | int):
        return norm(f"{v:.2f}") in text
    return bool(norm(str(v))) and norm(str(v)) in text


def in_order(text: str, upright: str) -> float:
    """Share of the characters of text that appear, in the same order, in the upright page's text."""
    matcher = SequenceMatcher(None, text, upright, autojunk=False)
    return sum(b.size for b in matcher.get_matching_blocks()) / max(1, len(text))


def read(pages: list) -> dict:
    """OCR text (normalised) and whether a QR bill decoded."""
    text = " ".join(" ".join(boxes_to_lines(ocr_page(p))) for p in pages)
    return {"text": norm(text), "qr": decode_qr_bill(pages) is not None}


def one(doc_id: str, stress: bool) -> dict:
    """Readings of one invoice. The raw readings are kept across runs; pre is redone when
    PRE_VERSION changes, so a preprocess change only costs the preprocessed OCR."""
    path = CACHE / f"{doc_id}.json"
    cached = read_cache(path) or {}
    if cached.get("pre_version") == PRE_VERSION and (not stress or "stress" in cached):
        return cached
    pages = render_pages(DATA / "train" / f"{doc_id}.pdf")
    pre = [preprocess(p) for p in pages]
    out = {
        "id": doc_id,
        "pre_version": PRE_VERSION,
        "applied": [a for _, a in pre],
        "raw": cached.get("raw") or read(pages),
        "pre": read([p for p, _ in pre]),
    }
    if stress:
        out["stress"] = {}
        for name, turn in STRESS.items():
            bent = turn(pages[0])
            fixed, applied = preprocess(bent)
            old = (cached.get("stress") or {}).get(name) or {}
            out["stress"][name] = {
                "raw": old.get("raw") or read([bent]),
                "pre": read([fixed]),
                "applied": applied,
            }
    write_cache(path, out)
    return out


def _one(args: tuple[str, bool]) -> dict:
    return one(*args)


def table(rows: list[dict], variants: list[str]) -> pd.DataFrame:
    df = pd.DataFrame(rows)
    t = df.groupby("field")[variants].mean()
    t.loc["ALL fields"] = df[variants].mean()
    t["n"] = df.groupby("field").size()
    t.loc["ALL fields", "n"] = len(df)
    return t.astype({"n": int})


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--stress", type=int, default=60)
    ap.add_argument("--workers", type=int, default=4)
    args = ap.parse_args()

    gt = pd.read_csv(DATA / "train.csv").set_index("id")
    scans = [
        p.stem
        for p in sorted((DATA / "train").glob("*.pdf"))
        if not text_layer(p) and p.stem in gt.index
    ]
    if args.limit:
        scans = scans[: args.limit]
    jobs = [(d, i < args.stress) for i, d in enumerate(scans)]
    with ProcessPoolExecutor(args.workers) as pool:
        results = list(pool.map(_one, jobs))

    rows, stress_rows, qr, stress_qr, applied = [], [], [], [], []
    for r in results:
        truth = json.loads(gt.loc[r["id"], "extraction"])
        applied += r["applied"]
        qr.append({v: r[v]["qr"] for v in ("raw", "pre")})
        for name, path in FIELDS.items():
            v = get(truth, path)
            if v not in (None, ""):
                rows.append({"field": name, **{k: seen(v, r[k]["text"]) for k in ("raw", "pre")}})
        for kind, s in (r.get("stress") or {}).items():
            stress_qr.append(
                {
                    "kind": kind,
                    "raw": s["raw"]["qr"],
                    "pre": s["pre"]["qr"],
                    "order raw": in_order(s["raw"]["text"], r["raw"]["text"]),
                    "order pre": in_order(s["pre"]["text"], r["raw"]["text"]),
                }
            )
            for name, path in FIELDS.items():
                v = get(truth, path)
                if v not in (None, ""):
                    stress_rows.append(
                        {
                            "kind": kind,
                            "field": name,
                            "raw": seen(v, s["raw"]["text"]),
                            "pre": seen(v, s["pre"]["text"]),
                        }
                    )

    ap_df = pd.DataFrame(applied)
    qr_df = pd.DataFrame(qr)
    st = pd.DataFrame(stress_rows)
    sq = pd.DataFrame(stress_qr)
    lines = [
        "# DA23 Preprocessing scans and photos before OCR (train, issue #23)",
        "",
        f"{len(results)} train invoices without a text layer ({len(applied)} pages). A field counts as read when its",
        "ground-truth value occurs in the RapidOCR text (case, spaces and punctuation ignored; amounts as 1234.56).",
        "raw = 200 DPI render as before; pre = preprocess().",
        "",
        "## Real scans and photos: share of ground-truth fields found in the OCR text",
        "",
        table(rows, ["raw", "pre"]).to_markdown(floatfmt=".3f"),
        "",
        (
            f"QR bill decoded: raw {qr_df.raw.sum()}/{len(qr_df)}, pre {qr_df.pre.sum()}/{len(qr_df)},"
            f" raw or pre {(qr_df.raw | qr_df.pre).sum()}/{len(qr_df)}."
        ),
        "",
        (
            "Steps applied to the real pages: "
            f"warped {int(ap_df.warped.sum())}, CLAHE {int(ap_df.clahe.sum())}, turned {int((ap_df.rotation != 0).sum())},"
            f" deskewed {int((ap_df['skew'] != 0).sum())} (median |skew| of those"
            f" {ap_df['skew'][ap_df['skew'] != 0].abs().median():.2f} deg)."
        ),
        "",
    ]
    if len(st):
        by_kind = (
            st.groupby("kind")[["raw", "pre"]]
            .mean()
            .rename(columns={"raw": "fields raw", "pre": "fields pre"})
        )
        by_kind["order raw"] = sq.groupby("kind")["order raw"].mean()
        by_kind["order pre"] = sq.groupby("kind")["order pre"].mean()
        by_kind["qr raw"] = sq.groupby("kind").raw.mean()
        by_kind["qr pre"] = sq.groupby("kind").pre.mean()
        by_kind["n invoices"] = sq.groupby("kind").size()
        lines += [
            f"## Stress set: page 1 of {sq.groupby('kind').size().max()} invoices turned or tilted",
            "",
            "fields: share of ground-truth fields found in the OCR text (only fields printed on page 1 can be found);",
            "order: share of the OCR text in the upright page's reading order; qr: QR bill decode rate on page 1.",
            "",
            by_kind.to_markdown(floatfmt=".3f"),
            "",
        ]
    out = ROOT / "docs" / "da" / "23_ocr_preprocess.md"
    out.write_text("\n".join(lines), encoding="utf-8")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
