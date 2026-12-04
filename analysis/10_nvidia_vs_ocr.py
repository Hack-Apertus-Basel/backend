"""DA10: does NVIDIA Nemotron Parse see printed values that RapidOCR misses? (train, ground truth as reference)

For each scored text field, checks whether the ground-truth value appears in each reader's page text
(normalised: case, spaces and punctuation ignored; amounts also in 1'234.50 / 1.234,50 forms), and whether
the current Apertus pipeline (out/train/audit) got the field right. Writes docs/da/10_nvidia_vs_ocr.md.
Needs the Nemotron outputs in data/derived/nemotron_dl/nemotron/train/ (see scripts/nemotron/).
"""

import json
import re
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
NV = ROOT / "data" / "derived" / "nemotron_dl" / "nemotron" / "train"
PREP = ROOT / "data" / "cache" / "prepare"
AUDIT = ROOT / "out" / "train" / "audit"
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
TAG = re.compile(r"<[xy]_[0-9.]+>|<class_[A-Za-z-]+>")


def norm(s: str) -> str:
    return re.sub(r"[\W_]+", "", s.casefold())


def get(d: dict, path: tuple) -> object:
    for k in path:
        d = (d or {}).get(k)
    return d


def forms(v: object) -> list[str]:
    if isinstance(v, float | int):
        a = f"{v:.2f}"
        return [norm(a), norm(a.replace(".", ","))]
    s = norm(str(v))
    if re.fullmatch(r"che\d{9}", s):
        return [s]
    return [s]


def seen(v: object, text: str) -> bool:
    return any(f and f in text for f in forms(v))


def same(a: object, b: object) -> bool:
    if isinstance(a, float | int) and isinstance(b, float | int):
        return abs(a - b) < 0.005
    return a is not None and b is not None and norm(str(a)) == norm(str(b))


def main() -> None:
    gt = pd.read_csv(ROOT / "data" / "train.csv")
    rows = []
    for r in gt.itertuples():
        nv_path = NV / f"{r.id}.json"
        if not nv_path.exists():
            continue
        truth = json.loads(r.extraction)
        pages = json.loads(nv_path.read_text(encoding="utf-8"))["pages"]
        nv = norm(" ".join(TAG.sub(" ", p["raw"]) for p in pages))
        prep = json.loads((PREP / f"{r.id}.json").read_text(encoding="utf-8"))
        ocr = norm(" ".join(" ".join(lines) for lines in prep["ocr_lines"]))
        qr = norm(json.dumps(prep.get("qr_bill") or {}))
        ours = json.loads((AUDIT / f"{r.id}.json").read_text(encoding="utf-8"))["extraction"]
        for name, path in FIELDS.items():
            v = get(truth, path)
            if v in (None, ""):
                continue
            rows.append(
                {
                    "id": r.id,
                    "field": name,
                    "nv": seen(v, nv),
                    "ocr": seen(v, ocr) or seen(v, qr),
                    "ok": same(get(ours, path), v),
                }
            )
    df = pd.DataFrame(rows)
    n_docs = df.id.nunique()
    t = df.groupby("field").agg(
        n=("id", "size"),
        nvidia_sees=("nv", "mean"),
        rapidocr_sees=("ocr", "mean"),
        apertus_right=("ok", "mean"),
        wrong_nv_sees_ocr_not=("ok", lambda s: 0),
    )
    for f in t.index:
        sub = df[(df.field == f) & ~df.ok]
        t.loc[f, "wrong_nv_sees_ocr_not"] = int((sub.nv & ~sub.ocr).sum())
        t.loc[f, "wrong_total"] = len(sub)
    t = t.astype({"wrong_nv_sees_ocr_not": int, "wrong_total": int})
    lines = [
        "# DA10 NVIDIA Nemotron Parse vs RapidOCR (train)",
        "",
        f"{n_docs} train invoices with Nemotron output. 'sees' = the ground-truth value occurs in that reader's text",
        "(RapidOCR column also counts the QR bill). 'apertus_right' = current pipeline (out/train/audit).",
        "'wrong_nv_sees_ocr_not' = pipeline wrong, value visible to NVIDIA but not to RapidOCR/QR: the gain ceiling.",
        "",
        t.to_markdown(floatfmt=".3f"),
        "",
    ]
    out = ROOT / "docs" / "da" / "10_nvidia_vs_ocr.md"
    out.write_text("\n".join(lines), encoding="utf-8")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
