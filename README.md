# Hack Apertus Basel: "To Pay, or Not to Pay" (backend)

Team 1001 AI Labs. Challenge partner: Artificialy. Event: Hack Apertus Basel, 4-5 Dec 2026.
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

## Layout (do not rename or move template files)
| Path | What |
|---|---|
| `README.md`, `technical_report.md`, `challenge_description.md`, `LICENSE` | Template files |
| `utils/` | Given: schema models and the Kaggle scorer |
| `src/invoice_triage/` | Our pipeline, one package per stage |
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
- [ ] Technical report PDF `TeamName_Report.pdf` in the repo root (max 6 pages) and `technical_report.md` updated
- [ ] Demo video (max 2 min) linked at the top of `technical_report.md`
- [ ] Pitch deck PDF (max 10 slides)
- [ ] "Own work built during this event" ticked; every model used listed with version

Template submission requirements: `docs/template-README.md`.

## License
Apache-2.0 for code (see `LICENSE`). All HackApertus projects are open source.
