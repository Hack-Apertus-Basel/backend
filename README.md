# Hack Apertus Basel: "To Pay, or Not to Pay" (backend)

Team [placeholder]. Challenge partner: Artificialy. Event: Hack Apertus Basel, 4-5 Dec 2026.
Submission deadline: **Sat 5 Dec 2026, 14:30** (no extension).

Elsinore Research AG (fictional) receives invoices as PDFs, scans and phone photos in German, French,
Italian and English. Our pipeline reads each invoice, returns the printed fields as JSON and decides
`pay` or `not_pay`. Kaggle scores **extraction score x balanced decision accuracy**.

> Apertus reads. Plain code checks. A human decides.

## Principles
- **Apertus (v1.5, 8B or 70B) does the core AI work.** Open-weights helpers (OCR, QR decoding) are allowed.
  No closed model is ever called by the pipeline.
- **Everything checkable is checked by code**, not by a model: IBAN, UID and reference checksums, VAT arithmetic,
  vendor, blacklist and duplicate lookups in `elsinore.sqlite`.
- **Every change is measured.** One row per change in `experiments/RESULTS.md`, on out-of-sample folds.
- **Reproducible:** one command goes from the PDFs to `submission.csv`, with no manual step.
- **Built during this event.** No code from earlier events or from other products. See `CONTRIBUTING.md`.

## Quick start
```bash
make install                      # installs uv and the environment
cp .env.example .env              # then fill in LLM_API_KEY (never commit .env)
make download-data                # needs a Kaggle token and accepted competition rules
make test
make score PREDICTIONS=train_submission.csv
```
Environment variables: `LLM_NAME`, `LLM_BASE_URL`, `LLM_API_KEY` (Keera gateway, OpenAI-compatible).

## Windows (Git Bash) without make
Works with the Python you have (3.12, 3.13 or 3.14). Install with **uv**, not plain pip: the OCR package
`rapidocr-onnxruntime` declares "Python < 3.13" in its metadata, so pip refuses it on 3.13/3.14, while uv installs it
(it is pure Python; we checked identical OCR output and all tests on 3.14). Everything goes into `.venv/` in this
folder, which git ignores.
```bash
rm -rf .venv                          # only if an earlier attempt left a broken .venv
python -m pip install --user uv       # once; uv is open source (MIT/Apache-2.0)
python -m uv sync                     # creates .venv/ with your Python and installs everything from uv.lock
source .venv/Scripts/activate         # Mac/Linux: source .venv/bin/activate
```
Plain pip also works, but only on Python 3.12: `py -3.12 -m venv .venv`, activate, `python -m pip install -e .`

Not in git: unzip the Kaggle zip into `data/` (`data/train/`, `data/test/`, `data/elsinore.sqlite`,
`data/train.csv`), and create `.env` from `.env.example` with `LLM_NAME=apertus-v1-5-70b` and your `LLM_API_KEY`.

| make target | plain Python command |
|---|---|
| `make submission` | `python -m invoice_triage.ingest.prepare data/test --workers 4` then `python -m invoice_triage.run --split test --nvidia` (writes `out/test/submission.csv`; first `deactivate`, `python -m uv run scripts/nemotron/launch.py --download`, `source .venv/Scripts/activate` (needs `HF_TOKEN` in `.env`; uv lives in the system Python, not in the uv-made `.venv`) to fetch the NVIDIA readings, else it runs without them) |
| `make api` | `python -m uvicorn invoice_triage.api.app:app --host 0.0.0.0 --port 8000` (run the submission first) |
| `make test` | `python -m pip install pytest httpx tabulate` once, then `python -m pytest tests` |
| `make score PREDICTIONS=f.csv` | `python -m utils.score f.csv data/train.csv` (train predictions: `python -m invoice_triage.ingest.prepare data/train --workers 4` then `python -m invoice_triage.run --split train`) |

## Layout (do not rename or move template files)
| Path | What |
|---|---|
| `README.md`, `technical_report.md`, `challenge_description.md`, `LICENSE` | Template files |
| `utils/` | Given: schema models and the Kaggle scorer |
| `src/invoice_triage/` | Our pipeline, one package per stage |
| `src/invoice_triage/enrich/` | For the UI: supplier address book (records + invoices + logged changes), Zefix check, bill categories |
| `tests/` | Template tests plus ours |
| `docs/` | Plan, architecture, data analysis, template README |
| `experiments/RESULTS.md` | Experiment log (the most important judged item) |
| `data/` | Kaggle data, git-ignored |

Pipeline stages in `src/invoice_triage/`: `ingest` -> `qr` -> `ocr` -> `extract` (Apertus) -> `normalise` ->
`validate` (plain code) -> `decide` -> `report` (`submission.csv`) and `eval` (folds and scoring).
`validate` already has checksum and amount helpers with tests.

## Team workflow
`main` is always working. Nobody pushes to `main`.
1. `git pull`, then `git checkout -b <your-name>/<short-topic>`.
2. Work with your own Claude Code session on that branch; run `make lint test` before pushing.
3. Open a pull request into `main`; a teammate reviews; squash-merge.
4. Add a row to `experiments/RESULTS.md` if the change moves a score.
Details: `CONTRIBUTING.md`. Claude Code instructions: `CLAUDE.md`. Plan: `docs/PLAN.md`.

## Submission checklist (Sat 14:30)
- [ ] Public GitHub repo with the template layout, running end to end
- [ ] `submission.csv` on Kaggle; two submissions selected for the private leaderboard
- [ ] Technical report PDF `placeholder_report.pdf` in the repo root (max 6 pages) and `technical_report.md` updated
- [ ] Demo video (max 2 min) linked at the top of `technical_report.md`
- [ ] Pitch deck PDF (max 10 slides)
- [ ] "Own work built during this event" ticked; every model used listed with version

Template submission requirements: `docs/template-README.md`.

## License
Apache-2.0 for code (see `LICENSE`). All HackApertus projects are open source.
