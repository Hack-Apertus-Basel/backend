# Handover for Fahim: OCR, benchmarks and tests (branch `upgrade/layers`)

Written 2026-12-04 night. Alaa's branch, cut from `main`; **nothing in `main` or any other branch was changed**.
`main` was merged INTO this branch three times (latest: `3e50d40`, your PRs #13 to #18). 167 tests pass.
Everything here is reviewable as new files; only `pyproject.toml`/`uv.lock` (openpyxl, drafthorse) and
`experiments/RESULTS.md` (Kaggle rows) touch existing files. Take what you want by cherry-pick or PR; we will not push to `main`.

## 1. Where the score stands

| Submission | Public Kaggle | Source |
|---|---|---|
| E10 (`submission_E10_200f68e.csv`) | 0.96680 | board, 3rd |
| E12 (`submission_E12_16aea89.csv`, your final candidate) | 0.97769 | your log |
| E13 | 0.97763 | your log; reverted |

Leaders on the public board: 0.99707 and 0.99507. We are ~0.017 to 0.019 behind (about 2 invoices of the ~100 in the public half).

Honest numbers: E7-full on train was 0.9646 BEFORE the train-tuned fixes; E8-E10 took train to 0.9916 but E10 scored 0.9668 on test.
The train 0.9916 is in-sample for the fixes (`RESULTS.md` says "out-of-sample folds" but no folds existed). `eval/folds.py` adds them.

## 2. What the 600 invoices are (`doctype.py`, features per PDF)

| Type | Train | Test (200) |
|---|---|---|
| Digital PDF (text layer) | 42 | 18 |
| Gray scan (A4) | 110 | 59 |
| Color scan (A4) | 87 | 35 |
| Phone photo (4:3 page) | 161 | 88 |

182 of 200 test invoices need OCR; 44% are phone photos (about 3x lower sharpness, dark borders, perspective). Classification rule:
no embedded image -> digital; aspect < 1.38 -> phone photo; 8-bit image -> gray scan; else colour scan. Contact sheet checked by eye.

## 3. Tests and checks run (with results)

| Check | Result |
|---|---|
| Unit tests on this branch | 167 pass (incl. 24 new files of tests) |
| Apertus 70B reading phone-photo IMAGES directly (3 train photos, 1.6x render) | **3/14, 2/14, 5/15 fields right.** Put Elsinore as issuer, invented IBAN/UID (`CHE-123.456.789`), wrong digits. Do NOT use vision for extraction. Small test, but the invented values rule it out. |
| Empty fields in the E12 test file (32 invoices: 15 UID, 7 number, 6 IBAN, 4 total; all `not_pay`) re-OCR'd with RapidOCR + QR | No printed UID/IBAN/total found. Consistent with truly unprinted; not proof (same reader). Number search was crude. Your own review reached the same conclusion for "total". |
| RapidOCR baseline in `ocr_bakeoff` on 24 cached train invoices | 85% of gold values found overall (number 100, iban 100, uid 95, name 88, issue date 67, due date 62, subtotal 75, total 77, street 79, city 100). Languages in the sample: en 9, it 9, fr 3, de 3. German name 33%, street 0% (n=3, umlauts). Small sample. |
| Export checks | pain.001 control sums, QR/RF reference checks, ledger formats, pay gate (blocked: blacklisted, already paid, injection, not_pay, no reviewer) |
| PDF/A-3 | veraPDF 1.28 `--flavour 3b`: 92 of 92 test archives PASS (found and fixed two failures: trailer /ID, MIME subtype escaping). The Factur-X 1.09.2 XML passes the official ZUGFeRD schema and schematron (KoSIT validator 1.5.0 with the ferd-net configuration): 78 of 78 archives accepted. Archives are built only where printed VAT equals net x rate to the cent; the other 14 test invoices need a human VAT split. |

## 4. OCR plan and what to run

Readers today: RapidOCR (CPU) + zxing QR + Nemotron Parse 2.0 (your HF job). Keera key works (`LLM_API_KEY=proxy-injected` in the cloud sandbox).

Added for OCR work:
- `ocr/boxes.py`: geometry from engine output; min-confidence per merged line; scale-invariant line grouping.
- `guard/ocr_guard.py`: guard on OCR text (de/fr/it/en + decision-steering phrases); `guard/input_guard.py` donor regex guard.
- `eval/printed.py`: is a value printed, as a whole token (Swiss amounts, dates, IBAN/ref/UID). `not_found_report`.
- `eval/folds.py`: stratified deterministic 5 folds, `split()`.
- `eval/lang.py` + `eval/ocr_bakeoff.py`: per-field, per-language (de/fr/it/en) and per-document-type reading scores, accent-sensitive, on shared ids.
- `scripts/ocr_models/{job,launch}.py`: ONE HF GPU job for any vision OCR model; uniform JSON `{"id","engine","pages":[{"text","size"}]}`. **UNTESTED.** Check the model card (some need their own processor), run `--limit 2` first.
- `extract/lines.py`: line items as a SEPARATE Apertus pass (Kaggle schema untouched), reconcile vs net subtotal, only trusted lines enter EN 16931.

Smoke test (from a machine with HF access; $10 HF credit is on Alaa's personal account, ~$1/GPU hour on a10g-small):
```
python -m uv run scripts/ocr_models/launch.py zai-org/GLM-OCR --split train --limit 2
python -m uv run scripts/ocr_models/launch.py xiaomi-research/Xiaomi-OCR-0 --split train --limit 2
hf download reazulislam/elsinore-invoices-private --repo-type dataset --include "ocr/*" --local-dir data/derived/ocr
uv run python -m invoice_triage.eval.ocr_bakeoff --engine rapid=data/cache/prepare --engine glm=data/derived/ocr/ocr/zai-org-glm-ocr/train --engine xiaomi=data/derived/ocr/ocr/xiaomi-research-xiaomi-ocr-0/train --types <doctype2.json>
```
The job reads PDFs from your private dataset `reazulislam/elsinore-invoices-private`; the token needs read access or set `OCR_REPO` to a copy.

## 5. Published OCR benchmarks (research, not our data)

No public benchmark covers Swiss invoices or phone photos of invoices. Scores are mostly self-reported; versions are not comparable.

| Model | Score | Size | Note |
|---|---|---|---|
| GLM-OCR | OmniDocBench 94.6 (v1.5), 95.2 (v1.6) | 0.9B | best clean-doc; GGUF exists; real-capture track of PureDocBench 58.3 vs 63.3 overall |
| Unlimited-OCR (Baidu) | 93.2 (v1.5), 93.9 (v1.6) | 3B | authors' result |
| DeepSeek-OCR-2 | 91.1 (v1.5) | 3B | |
| dots.ocr | 88.4 (v1.5), 90.8 (v1.6) | 3B | |
| Chandra OCR 2 | olmOCR-Bench 85.8 | 5B | other benchmark |
| Surya OCR 2 | olmOCR-Bench 83.3 | 0.65B | CC-OCR F1: fr 63.8, de 57.6, it 51.9 |
| Xiaomi-OCR-0 | Wild-OmniDocBench 87.94 (camera-captured) | 0.9B | only camera-track score found |

Languages: GLM-OCR lists en, fr, de (Italian not named). No per-language scores for the others. Models average lowest on German and French,
highest on English. For us the risk is umlauts/accents in names and addresses, so the bake-off scores those fields per language.
Shortlist: GLM-OCR, Xiaomi-OCR-0 (phone photos), one 3B-5B model on the GPU job, plus RapidOCR and Nemotron as baselines.
Mac (16 GB M4): models under ~1B run next to Apertus 8B 4-bit; 3B tight; 5B no. Local 8B scored 0.875 vs 70B 0.9585 in your E5, so the leaderboard run stays on the 70B API.

Sources: GLM-OCR report arxiv.org/pdf/2603.10910; Unlimited OCR arxiv.org/pdf/2606.23050; Xiaomi-OCR-0 arxiv.org/pdf/2609.36136;
TeleOCR arxiv.org/pdf/2608.12898; OvisOCR3 arxiv.org/pdf/2610.33066; Surya OCR 2 huggingface.co/datalab-to/surya-ocr-2;
multilingual MDU arxiv.org/pdf/2611.14758; regolo.ai and pasqualepillitteri.it comparison posts.

## 6. Suggested next steps

1. Run the smoke tests, then the bake-off on ~30 train phone photos with `--ids`; run the winner on the 200 test invoices and feed it to Apertus as another reading (like `--nvidia`).
2. Same-vendor retrieval from train (55% of test vendors appear in train), excluding the invoice's own fold.
3. Score every change on held-out folds before it touches `reconcile.py`.
4. Fine-tuning Apertus (LoRA, a few epochs, GPU, fixed held-out split, train on text from 2 to 3 readers) is NOT built.
5. Open: confirm the pain.001 version and debtor agent with the bank; Bexio field names unverified.

## 7. Not done / caveats

- The export layer (ledger, pain.001, Bexio draft, PDF/A-3, lines) is not wired into `api/app.py`; the frontend contract has no lines/payment fields.
- Nothing here changes `submission.csv` or the Kaggle schema.
- Hugging Face is blocked from the cloud sandbox, so no OCR model has been run by us yet.

## 8. Running everything on a WSL Ubuntu 24.04 machine (branch only, nothing goes to `main`)

```
git clone -b upgrade/layers https://github.com/Hack-Apertus-Basel/backend.git && cd backend
scripts/wsl_run.sh setup      # uv + deps; creates .env (fill LLM_API_KEY, HF_TOKEN, LLM_NAME=apertus-v1-5-70b)
scripts/wsl_run.sh data       # Kaggle data (needs KAGGLE_API_TOKEN) + Nemotron readings
scripts/wsl_run.sh main       # main unchanged: out/test/submission.csv + out/test/audit/
scripts/wsl_run.sh layers     # guard, printed check, line items, ledger, PDF/A-3 -> out/test/layers/
scripts/wsl_run.sh ocr zai-org/GLM-OCR --limit 2    # optional local Hugging Face OCR smoke test
```
`run_layers` only reads main's audit files; the Kaggle `submission.csv` is untouched. Local OCR output lands in
`data/derived/ocr/<model>/test/` and can be scored with `eval.ocr_bakeoff`. Feeding a new reading into the Apertus prompt
needs an edit to `extract/apertus.py` (Fahim's file) and has not been done.
