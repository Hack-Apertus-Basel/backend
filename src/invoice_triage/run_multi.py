"""Main's pipeline with EXTRA OCR readings in the Apertus prompt, without editing main's files.

    uv run python -m invoice_triage.run_multi --reading glm=data/derived/ocr/zai-org-glm-ocr/test \\
        --split test --nvidia --out out_multi

Each --reading name=dir is a folder of <id>.json (scripts/ocr_models output). The text is added to the prompt as
another reading, after the OCR, text layer, Nemotron text and QR payload. All other flags are main's (run.py).
The prompt-hash cache keys on the full prompt, so new readings mean new Apertus calls and old answers stay valid.
"""

import sys
from pathlib import Path

from invoice_triage import run
from invoice_triage.eval.ocr_bakeoff import load_engine
from invoice_triage.extract import apertus

LIMIT = 12000
_original_prompt = apertus.build_user_prompt
_original_prepare = run.prepare


def prompt_with_readings(prep: dict) -> str:
    base = _original_prompt(prep)
    parts = [
        f"=== Another reading: {name} (a vision OCR model; it can drop or invent characters, so take "
        f"digits of IBAN, reference and UID from the QR bill or the readings above when they differ) ===\n"
        + text[:LIMIT]
        for name, text in (prep.get("extra") or {}).items()
        if text
    ]
    return "\n\n".join([base, *parts])


def install(readings: dict[str, dict[str, str]]) -> None:
    """Attach readings to every prepared invoice and make the prompt show them."""

    def prepare(pdf: Path) -> dict:
        prep = _original_prepare(pdf)
        return {**prep, "extra": {n: r.get(prep["id"], "") for n, r in readings.items()}}

    run.prepare = prepare
    apertus.build_user_prompt = prompt_with_readings


def main() -> None:
    argv, readings, i = [], {}, 1
    while i < len(sys.argv):
        if sys.argv[i] == "--reading":
            name, directory = sys.argv[i + 1].split("=", 1)
            readings[name] = load_engine(Path(directory))
            i += 2
        else:
            argv.append(sys.argv[i])
            i += 1
    sys.argv = [sys.argv[0], *argv]
    install(readings)
    run.main()


if __name__ == "__main__":
    main()
