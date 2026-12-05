# paytime · Backend

**Read every invoice Elsinore Research AG receives, return the printed fields as JSON, and decide `pay` or `not_pay`, with the open Swiss LLM Apertus.**

[![License: Apache 2.0](https://img.shields.io/badge/license-Apache%202.0-blue.svg)](LICENSE)
[![Python 3.12+](https://img.shields.io/badge/python-3.12%2B-3776AB.svg?logo=python&logoColor=white)](pyproject.toml)
[![uv](https://img.shields.io/badge/env-uv-DE5FE9.svg)](https://docs.astral.sh/uv/)
[![FastAPI](https://img.shields.io/badge/FastAPI-009688.svg?logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![Model: Apertus v1.5 70B](https://img.shields.io/badge/model-Apertus%20v1.5%2070B-D52B1E.svg)](https://huggingface.co/swiss-ai/Apertus-v1.5-70B)
[![Kaggle public: 0.9777](https://img.shields.io/badge/Kaggle%20public-0.9777-20BEFF.svg?logo=kaggle&logoColor=white)](https://www.kaggle.com/competitions/hackapertus-artificialy)

[Frontend](https://github.com/Hack-Apertus-Basel/frontend) · [Technical report](technical_report.md) · [Experiment log](experiments/RESULTS.md) · [Demo video](https://youtu.be/UexvAn0-1Bw?si=SnSJmeoTXAnS2pj_) · [Challenge](challenge_description.md) · [Contributing](CONTRIBUTING.md)

> **Apertus reads. Plain code checks. A human decides.**

![paytime review desk: the original invoice with evidence boxes next to the extracted values](docs/screenshots/review.jpg)

paytime is an open-source invoice desk. It reads invoices that arrive as PDFs, scans and phone photos in German, French, Italian and English, extracts the fields a payment needs as they are printed, checks everything that can be checked with plain code, and decides `pay` or `not_pay` with a transparent rulebook. Every refusal comes with a stated cause, the evidence and how to fix it. Accounts-payable staff review and override decisions in the web app from the [frontend repo](https://github.com/Hack-Apertus-Basel/frontend).

It was built for the Artificialy challenge *"To Pay, or Not to Pay"* at [Hack Apertus](https://hackapertus.ch/) Basel, 4-5 December 2026, by team [placeholder]: Tomas Strnadel, Daria Horica, Reazul Islam Fahim, Alaa Tahareddine-Salathe.

## Quick start

```bash
git clone https://github.com/Hack-Apertus-Basel/backend.git && cd backend
make install                    # installs uv and the Python 3.12 environment
cp .env.example .env            # add LLM_API_KEY (Keera gateway); never commit .env
make download-data              # needs a Kaggle token and the accepted competition rules
make submission                 # test PDFs -> out/test/submission.csv
make api                        # review API on http://localhost:8000/docs
```

More options in [Run it locally](#run-it-locally).

---

## Contents

- [The problem](#the-problem)
- [What it does](#what-it-does)
- [Screenshots](#screenshots)
- [Results](#results)
- [How it works](#how-it-works)
- [The rulebook](#the-rulebook)
- [Models used](#models-used)
- [Tech stack](#tech-stack)
- [Run it locally](#run-it-locally)
- [Configuration](#configuration)
- [Commands](#commands)
- [API](#api)
- [Project structure](#project-structure)
- [Limitations](#limitations)
- [Code provenance](#code-provenance)
- [Contributing](#contributing)
- [Hack Apertus submission](#hack-apertus-submission)
- [License](#license)

---

## The problem

Elsinore Research AG, a fictional company in Basel, receives invoices from its vendors as generated PDFs, scans and phone photos, in four languages. Some of them must not be paid: an unknown or blacklisted vendor, an invalid UID or IBAN, an invoice already paid, VAT that does not add up. Of the 200 test invoices only 18 have a text layer; 88 are phone photos and 94 are scans, so for 91% of them OCR is the only source of text.

The Kaggle leaderboard scores **extraction score × balanced accuracy** of the pay / not_pay decision. Extraction is judged against what is *printed*: a typo or a wrong total on the page is the right answer.

## What it does

| | |
| --- | --- |
| **Ingest** | Renders every page at 200 dpi (pypdfium2) and reads the text layer when there is one. |
| **QR bill** | Decodes the Swiss QR bill (zxing-cpp) and parses IBAN, amount, currency and reference, as an exact digital cross-check. Decodes on 107 of the 200 test invoices. |
| **Read** | Two readers transcribe the page: RapidOCR on CPU, and NVIDIA Nemotron Parse 2.0 for text and layout. They only transcribe; they never extract fields or decide. |
| **Extract** | Apertus v1.5 70B turns the readings into the schema fields: temperature 0, 3 readings combined field by field, one repair turn when the JSON does not parse. |
| **Reconcile** | Plain code: Swiss amount formats, month-name dates in four languages, IBAN and UID repairs from the other reader, and the *printed-value check*: a value that is not printed on the page becomes `null`. |
| **Decide** | A rulebook of 12 rules (R1-R12) checks the fields against `elsinore.sqlite` (140 vendors, 20 blacklist entries, 632 paid invoices). One failed rule means `not_pay`. |
| **Explain** | Fixed text per rule: what is wrong, the evidence, and how to fix it. One audit JSON per invoice. |
| **Review** | A FastAPI service feeds the review UI: page images with evidence boxes, failed rules, confirm / override with a logged history, field corrections, vendor pages with a Zefix check, categories, and accounting exports (invoice JSON, UBL 2.1 XML, Factur-X PDF/A-3). |
| **Learn** | Corrections and reviewer notes for a supplier are used on its next uploaded invoice (OCR memory and prompt examples). API uploads only; the batch run for Kaggle never uses it. |

## Screenshots

The review web app from the [frontend repo](https://github.com/Hack-Apertus-Basel/frontend), on its demo data.

| Invoice review: the page with evidence boxes next to the extracted values | A refused invoice: the problem to fix, stated in plain language |
| --- | --- |
| ![Invoice review](docs/screenshots/review.jpg) | ![On hold: IBAN mismatch](docs/screenshots/on-hold.jpg) |
| **Flow: invoices by status (ready, review, on hold, reading)** | **List: search and filter every invoice** |
| ![Flow](docs/screenshots/flow.jpg) | ![List](docs/screenshots/list.jpg) |

## Results

| Set | Extraction | Decision (balanced accuracy) | Score |
| --- | --- | --- | --- |
| **Kaggle public leaderboard** (about 100 of the 200 test invoices) | | | **0.9777** (E12, 3rd on the public board at submission) |
| Train, 400 invoices (in-sample, see below) | 0.997 | 0.995 | 0.9916 |
| Rulebook alone on the gold fields (decision ceiling of the rules) | 1.000 | 0.972 | 0.972 |

**Honest reading.** The rules and normalisers were developed on the 400 train invoices, so the train number is in-sample and is not an estimate of test performance. The 1.4-point gap to the public leaderboard is the size of what we fitted to train, plus noise on about 100 public invoices. The only out-of-sample number we have is Kaggle's.

**How we got there.** Every change is one row in [`experiments/RESULTS.md`](experiments/RESULTS.md):

| # | Change | Score |
| --- | --- | --- |
| E1 | RapidOCR + QR + Apertus 70B + reconcile + rulebook (first 120 train) | 0.924 |
| E4 | Printed-number check, UID OCR repair | 0.960 |
| E5 | Same pipeline with Apertus 8B instead of 70B | 0.875 |
| E6 | 3 readings voted per field | 0.9585 |
| E7 | + Nemotron Parse as a second reading | 0.9646 |
| E10 | + spelling, issue-date, currency and RF-reference repairs | 0.9916 (public 0.9668) |
| E12 | + UID from the Nemotron text, unprinted-total fallback | 0.9916 (**public 0.9777**) |

Tried and rejected (reasons in the log): an issue-date prompt rule (E6a/b), same-vendor few-shot layout hints (E14), a "Sàrl" spelling normalisation (E13, the invoices print "Särl"), a vision-model reading of the test photos (Qwen3-VL-8B), and a learned decision model instead of the rulebook (decision tree 0.860, logistic regression 0.966, rulebook 0.972 on gold fields).

## How it works

```
PDF / scan / photo
  -> ingest      render pages (pypdfium2, 200 dpi), text layer when present
  -> qr          Swiss QR bill (zxing-cpp): IBAN, amount, currency, reference
  -> ocr         RapidOCR (CPU) + NVIDIA Nemotron Parse 2.0 (text and layout only)
  -> extract     Apertus 70B: schema JSON, 3 readings voted field by field
  -> normalise   reconcile: amounts, dates, IBAN/UID repairs, printed-value check
  -> validate    rulebook R1-R12 against elsinore.sqlite (plain code)
  -> decide      pay / not_pay + failed rules + explanation
  -> report      submission.csv (id, extraction, disposition) + one audit JSON per invoice
                     |
                     v
              FastAPI (api/)  <--  paytime web app (review, override, corrections)
```

Apertus does the core AI step: reading the text into fields. Apertus sees only the readings of one invoice, the optional QR payload and the schema. It has no tools and never sees the vendor table or the blacklist; those are used only by the rulebook. The model answer reaches the CSV only through schema validation, the printed-value check and the checksum and arithmetic rules.

## The rulebook

Recovered from the 400 labelled train invoices ([`docs/da/`](docs/da/)). Every refusal in train is a planted defect with a nameable cause: 169 fail exactly one rule, 50 fail two, none fail three. On gold fields, no rule ever fires on an invoice that was paid.

| Rule | Refuses when | Refused / fired (train, gold fields) |
| --- | --- | --- |
| R1 | UID, IBAN or exact name is on the blacklist | 37 / 37 |
| R2 | no UID printed | 29 / 29 |
| R3 | UID check digit (mod 11) wrong | 11 / 11 |
| R4 | UID not in the vendor table | 87 / 87 |
| R5 | same vendor and invoice number already paid | 31 / 31 |
| R6 | no IBAN printed | 20 / 20 |
| R7 | IBAN checksum (mod 97) fails | 10 / 10 |
| R8 | IBAN differs from the vendor's registered IBAN | 10 / 10 |
| R9 | no total printed | 14 / 14 |
| R10 | no invoice number printed | 8 / 8 |
| R11 | implied VAT rate outside 0-8.15% | 12 / 12 |
| R12 | printed VAT, net and total do not add up | 10 of 13 residual |

Not refusal reasons, as the data shows: typos in names or addresses, a missing payment reference, zero VAT. The vendor join is on the UID, never the name (11 unregistered UIDs print a registered vendor's name).

## Models used

| Model | Version | Role | When |
| --- | --- | --- | --- |
| [Apertus v1.5 70B](https://huggingface.co/swiss-ai/Apertus-v1.5-70B) | `apertus-v1-5-70b` via Keera / CSCS | Field extraction (the submitted configuration) | Runtime |
| [Apertus v1.5 8B](https://huggingface.co/swiss-ai/Apertus-v1.5-8B) | `apertus-v1-5-8b` | On-prem option (E5: 0.875), QLoRA experiment (not submitted) | Development / option |
| RapidOCR (PP-OCRv4 ONNX) | `rapidocr-onnxruntime` 1.4.4 | OCR text | Runtime |
| [NVIDIA Nemotron Parse 2.0](https://huggingface.co/nvidia/NVIDIA-Nemotron-Parse-2.0) | `nvidia/NVIDIA-Nemotron-Parse-2.0` | Second reading: text and layout only | Runtime (batch, GPU job) |
| zai-org/GLM-OCR, Nanonets-OCR2-3B | | Reader bake-off, not in the Kaggle file | Development |
| Qwen3-VL-8B-Instruct | | Photo-reading experiment, not submitted | Development |
| protectai/deberta-v3-base-prompt-injection-v2 | | Injection guard test, flagged every invoice, dropped | Development |
| Claude Code (Anthropic) | | Coding assistant; never called at runtime | Development |

zxing-cpp (QR decoding) and pypdfium2 (rendering) are libraries, not models. No closed model or proprietary AI API is called at runtime. Full list with licences: [technical report, section 8](technical_report.md).

## Tech stack

| Layer | Technology |
| --- | --- |
| Language | Python 3.12 (3.13 and 3.14 via uv), managed with [uv](https://docs.astral.sh/uv/) |
| Reading | pypdfium2, zxing-cpp, RapidOCR (onnxruntime), OpenCV, Pillow |
| Model access | `openai` client against the OpenAI-compatible Keera gateway |
| Checks | Plain Python, rapidfuzz, SQLite (`elsinore.sqlite`) |
| API | FastAPI, Uvicorn, Pydantic |
| Exports | openpyxl, drafthorse (Factur-X / PDF/A-3) |
| Analysis | pandas, scikit-learn, pyarrow |
| Quality | pytest, ruff |

## Run it locally

Needs Python 3.12+ and `make`. The Kaggle data is not in the repository.

```bash
make install                    # uv + .venv from uv.lock
cp .env.example .env            # LLM_NAME=apertus-v1-5-70b, LLM_BASE_URL, LLM_API_KEY
make download-data              # data/train, data/test, data/elsinore.sqlite, data/train.csv
make test                       # unit tests
make submission                 # out/test/submission.csv (about 30 min for 200 invoices)
make api                        # serve the results to the web app on port 8000
```

Every model answer is cached by prompt hash in `data/cache/llm`, so a rerun from the cache reproduces the same file. The Nemotron readings come from a GPU job (`scripts/nemotron/launch.py --download`, needs `HF_TOKEN`); without them the pipeline runs on RapidOCR alone and scores like E6.

<details>
<summary><b>Windows (Git Bash) without make</b></summary>

```bash
python -m pip install --user uv
python -m uv sync
source .venv/Scripts/activate
python -m invoice_triage.ingest.prepare data/test --workers 4
python -m invoice_triage.run --split test --nvidia
python -m uvicorn invoice_triage.api.app:app --host 0.0.0.0 --port 8000
```

</details>

## Configuration

`.env` (copy from `.env.example`, never commit it):

| Variable | Meaning |
| --- | --- |
| `LLM_NAME` | `apertus-v1-5-70b` (submitted) or `apertus-v1-5-8b` |
| `LLM_BASE_URL` | OpenAI-compatible endpoint, e.g. `https://gateway.keera.ch/api/v1` |
| `LLM_API_KEY` | Gateway key |
| `HF_TOKEN` | Only to start or download the Nemotron GPU job |

## Commands

`make help` lists them.

| Command | What it does |
| --- | --- |
| `make install` | Install uv and the environment into `.venv` |
| `make download-data` | Download the competition data from Kaggle into `data/` |
| `make submission` | Run the whole pipeline on `data/test` and write `out/test/submission.csv` |
| `make score PREDICTIONS=f.csv` | Score train predictions with the Kaggle metric |
| `make api` | Serve the review API on port 8000 |
| `make eda` | Run the data analysis scripts and write `docs/da/` |
| `make test`, `make lint`, `make format` | pytest, ruff check, ruff format |

Pipeline options: `python -m invoice_triage.run --split {train,test} [--nvidia] [--fewshot] [--limit N] [--ids ...] [--workers N] [--out DIR]`.

## API

Interactive docs at `http://localhost:8000/docs` once `make api` runs.

| Method and path | Purpose |
| --- | --- |
| `GET /health` | Liveness |
| `GET /invoices`, `GET /invoices/{id}` | List and detail: fields with evidence, failed rules, reason, models used |
| `GET /invoices/{id}/pages/{page}.png` | Page image for the evidence boxes |
| `POST /invoices` | Upload a PDF or image and run the pipeline on it |
| `POST /invoices/{id}/review`, `GET /invoices/{id}/reviews` | Confirm or override a decision; the logged history |
| `POST /invoices/{id}/corrections` | Field corrections (feed the supplier's next invoice) |
| `GET /vendors`, `GET /vendors/{id}`, `POST /vendors/{id}/changes` | Supplier address book and its change history |
| `GET /vendors/{id}/zefix`, `GET /invoices/{id}/zefix` | Check against the public Swiss company register (UI only, not in the decision) |
| `GET /vendors/{id}/behaviour`, `GET /invoices/{id}/watch` | Supplier behaviour profile and "worth a look" signals |
| `GET /categories`, `GET/POST /invoices/{id}/category` | Bill categories |

The full contract used by the web app is in the frontend repo, `docs/api-contract.md`.

## Project structure

| Path | What |
| --- | --- |
| `src/invoice_triage/ingest/` | Page rendering and text layer, cached preparation |
| `src/invoice_triage/qr/` | Swiss QR-bill decoding and parsing |
| `src/invoice_triage/ocr/` | RapidOCR reader, OCR boxes |
| `src/invoice_triage/extract/` | Apertus prompt, 3-reading vote, optional few-shot hints |
| `src/invoice_triage/normalise/` | Reconcile: amounts, dates, repairs, printed-value check |
| `src/invoice_triage/validate/` | Checksums and the rulebook R1-R12 |
| `src/invoice_triage/decide/` | Explanation per rule |
| `src/invoice_triage/report/`, `run.py` | Batch run, `submission.csv` and audit files |
| `src/invoice_triage/api/` | FastAPI service for the web app |
| `src/invoice_triage/enrich/`, `learn/`, `export/` | Address book, Zefix, categories, behaviour; feedback loop; accounting exports |
| `src/invoice_triage/eval/` | Folds, printed-value and error reports |
| `utils/` | Given by the organisers: schema models and the Kaggle scorer |
| `tests/` | Unit tests |
| `analysis/`, `docs/da/` | Data analysis and the rulebook derivation |
| `experiments/RESULTS.md` | The experiment log, one row per change |
| `scripts/` | GPU jobs (Nemotron, OCR bake-off, QLoRA) |
| `data/`, `out/` | Kaggle data and run outputs, git-ignored |

## Limitations

- The rules were mined from the training labels. A defect type that never appears in train would not be caught; 3 of the 13 refusals not explained by the mechanical rules remain unexplained.
- On gold fields the rulebook never refuses a valid invoice. With OCR errors, a misread digit can break a checksum and refuse one; phone photos are the main risk.
- The vendor table is partial: 72% of vendors have no registered IBAN, so R8 applies only where one exists.
- The gateway varies on about 10% of dates between live runs; reproducibility relies on the answer cache.
- Wide error bars: about 100 public test invoices; differences of a point are within noise.
- For the hackathon, the Nemotron step ran as a Hugging Face GPU job, so invoice images left the machine for that step (the invoices are fictional and public). In a deployment it runs on an on-prem GPU.

## Code provenance

The scoring path was written during the event. A few helper modules outside the scoring path (input guard, OCR boxes, provenance record) were reused from earlier 1001 AI Labs work; they are listed with their source in [`docs/donor-provenance.md`](docs/donor-provenance.md). The organisers have not confirmed the reuse rule.

## Contributing

`main` always works. Work on a branch `<your-name>/<topic>`, run `make lint test`, open a pull request, and add a row to `experiments/RESULTS.md` for any change that could move a score. Details in [CONTRIBUTING.md](CONTRIBUTING.md); instructions for Claude Code in [CLAUDE.md](CLAUDE.md).

## Hack Apertus submission

| | |
| --- | --- |
| Event | Hack Apertus Basel, 4-5 December 2026 |
| Challenge partner | Artificialy, "To Pay, or Not to Pay" |
| Team | [placeholder]: Tomas Strnadel, Daria Horica, Reazul Islam Fahim, Alaa Tahareddine-Salathe |
| Kaggle | [hackapertus-artificialy](https://www.kaggle.com/competitions/hackapertus-artificialy), public 0.9777 (E12) |
| Technical report | [technical_report.md](technical_report.md), [placeholder_report.pdf](placeholder_report.pdf) |
| Demo video | [YouTube](https://youtu.be/UexvAn0-1Bw?si=SnSJmeoTXAnS2pj_) |
| Template requirements | [docs/template-README.md](docs/template-README.md) |

## License

Code: Apache-2.0 (see [LICENSE](LICENSE)). Technical report: CC-BY-4.0. All Hack Apertus projects are open source.
