# Handover for Claude (Opus) running in WSL

Read this first. It tells you what the team built, what is where, how to connect your tools, and what to do next.
Written 4 Dec 2026 (night) by the Claude session that worked in the cloud on branch `upgrade/layers`.
Everything below marked **measured** was run; everything marked **plan / unverified** was not.

## 1. Who, what, when

- Team **1001 AI Labs**: Alaa (owner of the `upgrade/layers` work), Fahim (`main`, the pipeline), Tomas (frontend), Daria (database and backend).
- Case: Hack Apertus Basel, "To Pay, or Not to Pay" (Artificialy). Read invoices (PDF, scan, phone photo; DE/FR/IT/EN), return the printed fields as JSON, decide `pay` or `not_pay`.
- Score = extraction score x balanced accuracy of the decision. Public leaderboard is about 50% of the test set; the final ranking uses the other half. Do not tune to the public half.
- Deadlines: code freeze Sat 5 Dec 11:00, submission 14:30 (no extension), pitch 15:00.
- Deliverables: `submission.csv` (Kaggle), public repo, HF hub URL if models are produced, technical report (max 6 pages: on-prem data flow, guardrails, **list of every model used with version**), 2-minute demo video, pitch deck.

## 2. Hard rules (the owner said these explicitly)

1. **Never change `main` or any branch of Fahim, Tomas or Daria.** Work only on `upgrade/layers` (or a new branch of your own). Do not merge into main. Do not open a pull request unless Alaa asks.
2. The Kaggle `submission.csv` template (columns `id, extraction, disposition`) stays exactly as is.
3. **Apertus gives the answers** (extraction and decision). Vision/OCR models only transcribe. Plain code checks everything checkable.
4. **Paying is a human action.** The UI/export may show "pay" as a recommendation. Blocked for a blacklisted vendor, an already-paid invoice, or a prompt-injection flag (`export/invoice.py` `approve_payment`, `HARD_BLOCKS`).
5. Never paste or print secrets in chat or git. Tokens go in `.env` or the CLI's own store. `.env` is gitignored.
6. Every change that could move a score: `make test`, local fold score, one row in `experiments/RESULTS.md`.
7. Ask before force-pushing, deleting branches, or adding a non-open-source dependency. Do not copy code from earlier events (see `CONTRIBUTING.md`, `docs/donor-provenance.md`).
8. Short status updates: what changed, the new score, what is next.

## 3. Connect everything (WSL Ubuntu)

Repo (organisation **Hack-Apertus-Basel**, not 1001AILabs):

```bash
git clone --branch upgrade/layers --single-branch https://github.com/Hack-Apertus-Basel/backend.git backend-layers
cd backend-layers && git log --oneline -3
```

Tools and logins (the user types tokens into their own terminal, never into chat):

```bash
curl -LsSf https://astral.sh/uv/install.sh | sh          # uv
curl -LsSf https://hf.co/cli/install.sh | bash           # hf CLI
gh auth login && gh auth status                           # GitHub: the account must have access to Hack-Apertus-Basel/backend
hf auth login && hf auth whoami                           # Hugging Face
```

- **Kaggle**: competition `hackapertus-artificialy`. Rules must be accepted on the website. Put the API token where the Kaggle CLI expects it (`~/.kaggle/kaggle.json`, or the `KAGGLE_API_TOKEN` variable if your CLI version uses it; check `kaggle --help`). Then `make download-data`. The team already has the data zip from Fahim (`data.zip`, includes Nemotron readings); the Kaggle download is the source of truth.
- **Keera gateway (Apertus)**: OpenAI-compatible. `LLM_BASE_URL=https://gateway.keera.ch/api/v1`, `LLM_NAME=apertus-v1-5-70b` (also `apertus-v1-5-8b`), key in `LLM_API_KEY` inside `.env`. Alaa has the key.
- **Hugging Face token** in `.env` as `HF_TOKEN=...` too (the launchers read it). Needs: run Jobs, read the dataset. Jobs bill to that account (Alaa has a $10 credit).
- Preflight before spending credit:

```bash
hf download reazulislam/elsinore-invoices-private --repo-type dataset --include "pdf/train/doc-00aa7906af32.pdf" --local-dir /tmp/pre
hf jobs ps
```

A 404 on the first means the account cannot read Reazul's private dataset. Then either use Fahim's token, or upload `data/train` and `data/test` PDFs to your own private dataset and set `OCR_REPO=<owner>/<name>`.

Then `uv sync` (or `make install`), `cp .env.example .env`, fill the keys, `make test` (expect 171 passed).

Cloud-session facts you will not have in WSL: the cloud sandbox had credentials injected by a proxy (no real token visible) and Hugging Face was blocked there. In WSL you have the real network and the real tokens.

## 4. What exists, by branch

### `main` (Fahim) = the scoring pipeline

PDF -> pypdfium2 render -> Swiss QR bill (zxing) -> RapidOCR -> Apertus 70B (3 votes, temperature 0, prompt `a1-v5`, prompt-hash cache `data/cache/llm`) -> reconcile (printed spellings, IBAN/UID repairs) -> rules R1 to R12 -> explain.
Optional second reading: NVIDIA Nemotron Parse 2.0 text (`--nvidia`), produced by `scripts/nemotron` as HF GPU jobs, downloaded to `data/derived/nemotron_dl/nemotron/<split>/<id>.json`.
Rules (`validate/rules.py`): R1 blacklisted, R2 UID missing, R3 UID checksum, R4 vendor unknown, R5 already paid, R6 IBAN missing, R7 IBAN checksum, R8 IBAN not registered for vendor, R9 total missing, R10 number missing, R11 VAT rate impossible, R12 printed arithmetic. One failed rule means `not_pay`.
API (`api/app.py`, FastAPI): `/health`, `/invoices`, `/invoices/{id}`, page PNGs, upload, reviews, vendors, Zefix check, bill categories.
Run: `make submission`, or `python -m invoice_triage.run --split test --nvidia --workers 4 --out out`.

### `upgrade/layers` (this branch, 25+ commits, HEAD `35782f0` when written)

Never merged into main. Additions only; main's files are untouched.

| Path | What it does | State |
| --- | --- | --- |
| `export/invoice.py` | one `invoice.json` per invoice, `approve_payment` hard blocks | tested |
| `export/ledger.py` | ledger CSV and XLSX | tested |
| `export/pain001.py` | sandbox pain.001.001.09 payment file | **not XSD-validated**, bank/debtor agent unconfirmed; labelled simulated |
| `export/bexio.py` | Bexio draft JSON, `vat_bands` (only when printed VAT = net x rate to the cent) | Bexio field names **unverified** |
| `export/pdfa3.py` | PDF/A-3b with ONE attachment `factur-x.xml` (drafthorse; BASIC WL, or EN 16931 when lines reconcile). Audit JSON is a sidecar file (`audit_attachment=True` embeds it) | **measured: veraPDF 1.28 flavour 3b 78/78 pass; KoSIT validator 1.5.0 with the ferd-net ZUGFeRD config 78/78 accepted; Mustang 2.26.0 valid** |
| `extract/lines.py` | invoice line items as a separate Apertus pass, reconciled to the net subtotal | tested on cached samples |
| `eval/folds.py`, `printed.py`, `lang.py`, `ocr_bakeoff.py` | fold splits, "is the value printed" check, language tagging, OCR bake-off scored on train gold per field, language and kind | tested |
| `run_layers.py` | post-processes `out/<split>/audit` into `out/<split>/layers/` (invoice.json, ledger, `--lines`, `--pdfa3`) | tested |
| `run_multi.py` | `--reading name=dir` adds extra OCR readings to the Apertus prompt, then runs main's `run.main()` | tested |
| `scripts/ocr_models/hosted.py` | reader through HF Inference Providers (router) | **dev only: images leave the machine** |
| `scripts/ocr_models/job.py`, `launch.py` | HF GPU job: one or several comma-separated models one after another on one GPU, optional `*prompt-guard*` stage, `--kind photo|scan|digital`, `--prompt` | **UNTESTED on a GPU. Run the 2-invoice smoke test first.** |
| `scripts/ocr_models/kind.py` | classify a PDF: digital / photo / scan (test: 18 / 88 / 94) | measured |
| `docs/` | `handover-ocr-fahim.md`, `donor-provenance.md`, `mac-demo-plan.md`, this file | |

Note for the Kaggle template: never write the layers' output into `submission.csv`.

### Frontend (Tomas)

Separate repo, owned by Tomas; it talks to main's API. I did not have it in this sandbox when writing. Ask Alaa for the URL, then diff its API calls against `api/app.py`. Known gaps from the earlier comparison: it does not show invoice **lines** and the **payment fields** (IBAN, reference, QR data) that the layers export; the export layer is not wired into the API (put it in a separate router file, do not edit `app.py`).

### Database (Daria) and RAG

`data/elsinore.sqlite` (read-only in the pipeline, `Records.load`): `vendors` (140: uid, name, iban, address), `blacklist` (20: name, uid, iban, reason), `paid_invoices` (632: vendor, invoice number, dates, total, currency, paid_on). Rules R1, R4, R5, R8 read it.
`enrich/address_book.py`, `normalise/known.py` (known spellings from the records and train) and the Zefix check are on main.

**RAG is not built.** Plan (unverified): same-vendor retrieval. For a new invoice, find the vendor by UID/name/IBAN in `vendors` and `paid_invoices`, and give Apertus the vendor's record and 1 to 2 past invoices' printed layout as context. For honest scoring, exclude the invoice itself and its fold from retrieval, otherwise train scores leak. Daria owns the database; coordinate before adding tables. Do not edit the sqlite file.

## 5. Scores and findings (what is measured)

| Run | Public Kaggle | Train | Note |
| --- | --- | --- | --- |
| E10 | 0.96680 | 0.9916 (in-sample for fixes tuned on train) | |
| **E12** | **0.97769** | | best file: `data/submissions/submission_E12_16aea89.csv`, commit 16aea89 |
| E13 | 0.97763 | | reverted (the Sàrl change was wrong) |
| honest E7-full (train, before train-tuned fixes) | | 0.9646 | out-of-sample style estimate |

Leaders on the public board are at 0.99 to 1.000 with up to 21 uploads each. Daria's reading: they are probably fitting the public half. Do not copy probing. Our estimate must come from train folds.

- Re-running Apertus 70B + RapidOCR + Nemotron on the 200 test invoices reproduces E12 exactly (0 differences). So only a new reading source can change the last errors.
- **Qwen3-VL-8B as an extra reading (hosted, 88 test photos):** changed only 4 photos, no clear gain: one JSON parse failure that emptied an invoice, two invoice-number flips (a PO number and a payment reference), one IBAN dropped. **Not submitted.** On 23 train photos it saw the gold IBAN, issuer, totals and number 100% of the time (dates 74%, probably format). The honest test (train photos with and without the reading, scored on `train.csv`) is **not done yet**. That is your first scored experiment.
- Apertus 70B reading phone photos directly is poor (invented IBAN/UID; Elsinore as issuer). Keep vision models as transcribers.
- Main's `run.py` writes audits in file order, so one slow invoice hides all later ones until it finishes. It looks stuck; it is not (check `data/cache/llm` growth).
- Licences: Nemotron Parse 2.0 is OpenMDW-1.1 (card says commercial and non-commercial use; the licence text itself was not read). Qwen3-VL-8B is Apache-2.0. Prompt-Guard-2 is Meta-gated. Case rule: open-weights OCR helpers allowed. Ask organisers if "open" must be narrower.
- Data (`data/train.csv`, gold): 400 rows `id, extraction (JSON string), disposition`; 168 pay, 232 not_pay.

## 6. Run recipes

Main pipeline on test (cached prompts make reruns cheap):

```bash
export LLM_BASE_URL=https://gateway.keera.ch/api/v1 LLM_NAME=apertus-v1-5-70b   # LLM_API_KEY from .env
uv run python -m invoice_triage.run --split test --nvidia --workers 4 --out out
uv run python -m invoice_triage.run_layers --split test --out out --pdfa3       # export layer on top
```

Extra reading into the Apertus prompt, then compare with E12:

```bash
uv run python -m invoice_triage.run_multi --reading qwen3vl=data/derived/ocr/<model-slug>/test --split test --nvidia --out out_multi
```

Score an OCR reader on train gold:

```bash
uv run python -m invoice_triage.eval.ocr_bakeoff --engine name=data/derived/ocr/<model-slug>/train
```

HF GPU job (smoke test first, then photos only; several models in one job run one after another):

```bash
python -m uv run scripts/ocr_models/launch.py Qwen/Qwen3-VL-8B-Instruct --split train --kind photo --limit 2
python -m uv run scripts/ocr_models/launch.py Qwen/Qwen3-VL-8B-Instruct --split test --kind photo
python -m uv run scripts/ocr_models/launch.py "Qwen/Qwen3-VL-8B-Instruct,<parser model>,meta-llama/Llama-Prompt-Guard-2-86M" --split train --limit 2
```

`a10g-small` is 24 GB (about $1 per hour). Qwen3-VL-8B at bf16 is about 16 GB. Results land in the dataset repo under `ocr/<model>/<split>/`; fetch with `hf download`. Parser models need their own `--prompt` (copy it from the model card).

PDF validators (jars from Maven Central; keep them outside the repo): veraPDF `org.verapdf.apps:greenfield-apps` (`GreenfieldCliWrapper --flavour 3b`), KoSIT `de.kosit:validationtool:1.5.0` (`validationtool-1.5.0-standalone.jar -s scenarios.xml -r <config dir>` with the ferd-net ZUGFeRD config zip), Mustang `Mustang-CLI-2.26.0.jar --action validate --source file.pdf`.

## 7. Running on a Mac or on a GPU

- **MacBook Air M4, 16 GB, all local**: see `docs/mac-demo-plan.md`. Four models run in stages, not at once: OCR reader (GLM-OCR 0.9B, or Qwen3-VL-8B for photos), parser (dots.ocr 2B or Nanonets-OCR-s 3B; Nemotron Parse needs an NVIDIA GPU), Apertus 8B at 4-bit (about 4.5 GB), guard (Prompt-Guard-2-86M plus regex). Sizes are estimates; nothing was run on a Mac. Apertus 8B quality vs 70B on our readings is **not measured**: do that before any fine-tune.
- **DGX Spark (GB10, about 128 GB unified memory)**: everything fits at once; Apertus 70B at 4-bit (about 40 GB), Qwen3-VL-8B bf16, Nemotron Parse locally. Point `LLM_BASE_URL` at a local OpenAI-compatible server (for example vLLM). Single-stream 70B decoding will be slow (bandwidth about 273 GB/s); measure before promising. Check ARM builds of packages.
- **Hugging Face GPU jobs**: for training or bulk reading, as in section 6. Anything run on HF sends the invoices to HF: fine for development on synthetic data, but the report's on-prem story must name the local runtime.
- **Fine-tuning Apertus** (plan, unverified): LoRA on Apertus 8B from (readings text -> gold JSON), train folds only, one fixed held-out split, not five fold trainings. Train on gold, not on Nemotron outputs. Value is mainly distilling the 70B into a local 8B. OCR models do not make Apertus better at OCR (it never sees pixels); they change the text it is given.

## 8. Next steps, in order

1. WSL connection checks (section 3), then the 2-invoice GPU smoke test. Report the output.
2. Scored test of the photo reading on train: run the 88 train photos with and without the Qwen reading (and with an OCR specialist), compare against `train.csv` per field. Add a `RESULTS.md` row. Decide on evidence, not on the public score.
3. Measure Apertus 8B vs 70B on the same readings (folds), to decide if a fine-tune is worth it.
4. Wire the guard score into the pipeline: a high score forces `not_pay` with a review flag. Not wired yet.
5. Same-vendor retrieval (RAG) with fold exclusion, coordinated with Daria.
6. Export layer into the API as its own router file; show lines and payment fields in the frontend (with Tomas).
7. Open: pain.001 XSD validation and bank confirmation; Bexio field names; EN 16931 lines for the 14 test invoices that need a human VAT split; a reproducible one-command run for the technical report; the model list with versions and licences.
8. Only when Alaa asks: a pull request from `upgrade/layers` into `main`, so Fahim can pull `main` (instead of merging his work here).
