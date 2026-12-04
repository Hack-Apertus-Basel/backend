"""Which OCR reader prints the right values, per field, per language and per document type?

Scores a reading with the printed check (eval/printed.py): is the gold value found, as a whole token, in
the engine's text? That isolates the READER from Apertus. Accent-sensitive on purpose (umlauts, é, è, à).
All engines are compared on the same invoices only.

    uv run python -m invoice_triage.eval.ocr_bakeoff --gold data/train.csv \\
        --engine rapid=data/cache/prepare --engine glm=data/derived/ocr/zai-org-glm-ocr/train \\
        [--ids-file ids.txt] [--types data/.../doctype2.json]

An engine dir holds <id>.json in one of: {"pages":[{"text"}]} (scripts/ocr_models), {"pages":[{"raw"}]}
(Nemotron), or {"ocr_lines":[[...]]} (the RapidOCR prepare cache).
"""

import argparse
import csv
import json
import re
from collections import defaultdict
from pathlib import Path

from invoice_triage.eval.lang import detect_lang
from invoice_triage.eval.printed import FIELDS, _get, is_printed

EXTRA = ("issuer.address.street", "issuer.address.city")


def text_of(path: Path) -> str:
    d = json.loads(path.read_text(encoding="utf-8"))
    if "ocr_lines" in d:
        return "\n".join("\n".join(p) for p in d["ocr_lines"])
    return "\n".join(p.get("text") or p.get("raw") or "" for p in d.get("pages", []))


def load_engine(directory: Path) -> dict[str, str]:
    return {p.stem: text_of(p) for p in sorted(directory.glob("*.json"))}


def _squash(s: str) -> str:
    return re.sub(r"\s+", "", s).casefold()


def hit(field: str, value, text: str) -> bool | None:
    if value in (None, ""):
        return None
    if field in EXTRA:
        return _squash(str(value)) in _squash(text)
    return is_printed(field, value, text)


def score(
    engines: dict[str, dict[str, str]], gold: dict[str, dict], types: dict[str, str] | None = None
) -> dict:
    """Returns {engine: {"all": {field: (hits, n)}, "lang:de": {...}, "type:phone photo": {...}}} on shared ids."""
    ids = sorted(set.intersection(*(set(t) for t in engines.values())) & set(gold))
    lang = {i: detect_lang("\n".join(e[i] for e in engines.values())) for i in ids}
    out: dict = {}
    for name, texts in engines.items():
        groups: dict = defaultdict(lambda: defaultdict(lambda: [0, 0]))
        for i in ids:
            keys = ["all", f"lang:{lang[i]}"] + (
                [f"type:{types[i]}"] if types and i in types else []
            )
            for f in (*FIELDS, *EXTRA):
                h = hit(f, _get(gold[i], f), texts[i])
                if h is None:
                    continue
                for k in keys:
                    groups[k][f][0] += bool(h)
                    groups[k][f][1] += 1
        out[name] = {k: {f: tuple(v) for f, v in g.items()} for k, g in groups.items()}
    out["_ids"] = {
        "n": len(ids),
        "lang": {k: list(lang.values()).count(k) for k in set(lang.values())},
    }
    return out


def rate(h: tuple[int, int]) -> str:
    return f"{h[0] / h[1]:.0%}" if h[1] else "-"


def report(res: dict) -> str:
    names = [k for k in res if k != "_ids"]
    lines = [f"Compared on {res['_ids']['n']} invoices; languages {res['_ids']['lang']}", ""]
    groups = sorted({g for n in names for g in res[n]}, key=lambda g: (g != "all", g))
    for g in groups:
        fields = sorted(
            {f for n in names for f in res[n].get(g, {})}, key=lambda f: (*FIELDS, *EXTRA).index(f)
        )
        lines += [
            f"## {g}",
            "| field | n | " + " | ".join(names) + " |",
            "|---|---|" + "---|" * len(names),
        ]
        for f in fields:
            n = max(res[x].get(g, {}).get(f, (0, 0))[1] for x in names)
            lines.append(
                f"| {f} | {n} | "
                + " | ".join(rate(res[x].get(g, {}).get(f, (0, 0))) for x in names)
                + " |"
            )
        tot = [
            sum(h for h, _ in res[x].get(g, {}).values())
            / max(1, sum(n for _, n in res[x].get(g, {}).values()))
            for x in names
        ]
        lines += ["| **all fields** | | " + " | ".join(f"**{t:.0%}**" for t in tot) + " |", ""]
    return "\n".join(lines)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--gold", default="data/train.csv")
    ap.add_argument("--engine", action="append", required=True, help="name=directory")
    ap.add_argument("--ids-file")
    ap.add_argument("--types", help="doctype json from the analysis (list of {id, cls})")
    a = ap.parse_args()
    with Path(a.gold).open(encoding="utf-8") as fh:
        gold = {r["id"]: json.loads(r["extraction"]) for r in csv.DictReader(fh)}
    engines = {n: load_engine(Path(d)) for n, d in (e.split("=", 1) for e in a.engine)}
    if a.ids_file:
        keep = set(Path(a.ids_file).read_text(encoding="utf-8").split())
        engines = {n: {i: t for i, t in e.items() if i in keep} for n, e in engines.items()}
    types = (
        {d["id"]: d["cls"] for d in json.loads(Path(a.types).read_text(encoding="utf-8"))}
        if a.types
        else None
    )
    print(report(score(engines, gold, types)))


if __name__ == "__main__":
    main()
