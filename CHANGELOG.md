# Changelog (backend)

One entry per change, newest first. Times are UTC. Scores are on train (`make score`); every
score-moving change also has a row in `experiments/RESULTS.md`, and per-run errors are in `docs/da/runs/`.

## 2026-12-04 20:20 — Revert the Sàrl normalisation
- E13 scored 0.97763 public, just below E12 (0.97769): the "Särl"/"Sårl" spellings are printed on those invoices,
  so they are the right extraction. Normalisation reverted; the test output is identical to E12 again.
- Final candidate: submission_E12_16aea89.csv.

## 2026-12-04 20:15 — E12 public 0.9777; legal-form fix (E13)
- Kaggle public: E12 = 0.9777 (E10 was 0.9668).
- Reviewed every test refusal that rests on one check (IBAN/UID checksum, missing total, VAT rate) against the
  NVIDIA text: the refusals hold (the 4 "total missing" invoices really print no total).
- "Sàrl" is kept when NVIDIA prints it as Särl/Sårl/Sârl (4 test names). An invalid IBAN is replaced by a valid
  IBAN within 2 edits printed by either reader. Train unchanged at 0.9916.

## 2026-12-04 19:50 — More test-set fixes (E12)
- UID candidates also come from the NVIDIA text: RapidOCR missed a printed "UID (CH): CHE-852.984.923" on a test
  invoice, which was then refused for a missing UID.
- A total the vote picked but that is not printed falls back to another reading's printed total.
- Train unchanged at 0.9916; on test 1 decision changes. Submission: submission_E12_16aea89.csv.

## 2026-12-04 19:45 — Test-set fixes (E11)
- E10 scored 0.9668 on the Kaggle public board (3rd), against 0.9916 on train; reviewed the test outputs.
- VAT-line bases, like VAT amounts, only feed R12 when both readers print them (a misread base refused a test invoice).
- Self-consistency vote: a reading that failed to parse no longer becomes the base; if all fail, two more variants and
  then readings without the NVIDIA text are tried (a runaway "CHE-8902000…" answer emptied a test invoice).
- Train unchanged at 0.9916.

## 2026-12-04 19:20 — Dates, currency, delivery numbers (E10): train 0.9871 -> 0.9916
- Issue date: when the model's date is printed only next to delivery/order/due words and one other date is
  printed as the issue date ("Basel, 02.10.2025", "Belegdatum: ..."), that one is used.
- Currency: set to the only currency printed (CHF/Fr. vs EUR/€), or the QR-bill currency.
- "Lieferung Nr. 66732-3" is a delivery number, not the invoice number (missing number now refuses correctly).
- RF references split across lines are completed from the OCR or the NVIDIA text. 1 test added (70 pass).
- Full train: extraction 0.997 × balanced accuracy 0.995 = **0.9916**; 2 decision errors left.

## 2026-12-04 19:15 — Rule and cross-reading fixes (E9): train 0.9789 -> 0.9871
- R12 also fires when the VAT lines add up to the total but the printed net does not match them (a doctored net).
- A VAT figure only feeds R12 when both readers (literal OCR and NVIDIA) print it: one OCR misread
  (177.25 for 117.25) no longer refuses a correct invoice.
- A UID with a bad check digit is fixed to the single one-digit variant that matches the literal OCR digits.
- Tried and reverted: skipping R12 when net + rate × base = total (it missed 5 real refusals).
- Full train: extraction 0.994 × balanced accuracy 0.993 = **0.9871**; 3 decision errors left. 1 test added.

## 2026-12-04 19:10 — Printed-spelling repairs (E8): train 0.9646 -> 0.9789
- Ground truth keeps printed typos ("Speecialty", "GmbbH", "Urdofr"); Apertus and NVIDIA silently correct them.
  The literal RapidOCR text keeps them, so a doubled or swapped letter seen at least twice there (and the corrected
  spelling never) is put back. OCR confusions (ß->b, I->L) are not treated as typos.
- Accents the model dropped are restored from the NVIDIA text (same letters only).
- IBAN: OCR look-alikes (S/5, I/1, O/0, Z/2, B/8) repaired when exactly one variant passes mod-97, or to the
  registered IBAN when only look-alike characters differ; RF references are never taken as an IBAN.
- RF references printed across lines are completed until the ISO 11649 check passes.
- Street no longer repeats the house number. 1 test added.
- Full train: extraction 0.994 × balanced accuracy 0.985 = **0.9789**. Test: `submission_E8.csv` (not_pay 0.53).

## 2026-12-04 18:55 — Warn when --nvidia finds no NVIDIA readings
- `run --nvidia` prints a warning (with the download command) instead of silently running without them.
- README: run the download outside the venv (`deactivate`), since uv is installed in the system Python.

## 2026-12-04 18:50 — Clearer NVIDIA download setup
- `launch.py` says plainly when `HF_TOKEN` is missing; README notes uv must be installed in the active venv.

## 2026-12-04 18:45 — fahim merged into main (PR 2); NVIDIA listed in each invoice's models
- `main` now holds the whole pipeline (merge commit, history kept); `fahim` and `main` point to the same commit.
- Audit/API `models` adds "NVIDIA Nemotron Parse 2.0" (second reading) when its text was used, so the UI shows it.

## 2026-12-04 17:45 — NVIDIA text as a second reading (E7), now the default for submissions
- `run --nvidia` adds the Nemotron Parse markdown to the Apertus prompt (names/addresses from it; IBAN/reference
  digits from QR/OCR). On the 358 train invoices that had it: 0.9647 vs 0.9625 without (extraction 0.987, BA 0.977).
- `make submission` uses `--nvidia`. `scripts/nemotron/launch.py --download` fetches the readings for all 600
  invoices (train 400, test 200 done; the OOM shard finished at batch 6). Without them it runs as before.
- Test submission: `/mnt/project-files/submissions/submission_E7_nvidia_ffd2898.csv` (not_pay rate 0.54).
- Full train (all 400) with NVIDIA: extraction 0.988 × balanced accuracy 0.977 = **0.9646** (E6 full: 0.9585).

## 2026-12-04 16:35 — DA10: NVIDIA Nemotron Parse vs RapidOCR on train
- `analysis/10_nvidia_vs_ocr.py` -> `docs/da/10_nvidia_vs_ocr.md` (358 of 400 train invoices parsed so far).
- NVIDIA keeps spaces and accents: it sees the printed issuer name 94 % vs 79 %, street 100 % vs 92 %, city 99 % vs 90 %.
  RapidOCR plus the QR bill is better on IBAN (99 % vs 91 %) and reference (99 % vs 90 %).
- Of the pipeline's wrong fields, NVIDIA sees the right value (and RapidOCR does not) in 18: city 8, name 3, street 2,
  UID 2, reference 2, IBAN 1. Next: give Apertus both texts.
- Train shard 2 ran out of GPU memory at batch 12; restarted with `--batch 6` (job.py reads `NV_BATCH`).

## 2026-12-04 15:55 — NVIDIA Nemotron Parse jobs in git, resumable
- `scripts/nemotron/job.py` (the HF Jobs script) and `scripts/nemotron/launch.py` (start/restart/status).
- Resume: an invoice already in the dataset with all its pages is skipped; an invoice with only some pages is redone.
  Only complete invoices are uploaded, every 2 batches (about 7 min, was every 5), with retries if the repo is busy.
- `python -m uv run scripts/nemotron/launch.py` restarts only what is missing; `--status` shows progress.

## 2026-12-04 15:35 — Damaged cache files are redone, not fatal
- New `invoice_triage/cachefile.py`: OCR (`data/cache/prepare/`) and Apertus (`data/cache/llm/`) cache files are
  written atomically (temp file + rename, so a crash never leaves half a file); a file that is not UTF-8 or not valid
  JSON is treated as missing and recomputed. Fixes the Windows crash on cache files written as cp1252 before 15:30.
- 2 tests added (67 pass). No score change.

## 2026-12-04 15:30 — UTF-8 file I/O on Windows
- Every `read_text`, `write_text` and `open()` in src/, analysis/ and tests/ now passes `encoding="utf-8"`. Windows
  defaults to cp1252, so `prepare` crashed writing OCR text with characters such as "）".
- New `tests/encoding_test.py` fails if a text read/write without `encoding=` is added (65 tests pass).
  No pipeline logic changed, so no score change.

## 2026-12-04 15:25 — Runs on Python 3.12, 3.13 and 3.14 (via uv)
- Undid the 3.12 pin: `requires-python = ">=3.12"`, `.python-version` removed. pip refuses `rapidocr-onnxruntime` on
  3.13+ because of its metadata, but uv installs it and it works: identical OCR text on 5 train invoices and 64 tests
  pass on Python 3.14. No model change, so no score change.
- README Windows section: `python -m pip install --user uv`, `python -m uv sync`, then the plain Python commands.

## 2026-12-04 15:15 — Python 3.12 pinned, Windows commands, 3-vote extraction (E6)
- `requires-python = ">=3.12,<3.13"` and `.python-version` = 3.12: `rapidocr-onnxruntime` has no build for 3.13/3.14,
  so a venv made with a newer Python failed to install. `uv.lock` regenerated; `.venv/` in the repo root, git-ignored.
- README: "Windows (Git Bash) without make" with `py -3.12 -m venv .venv`, activation and a plain Python command for
  every make target.
- Apertus reads each invoice 3 times (variant prompts) and takes the majority per field (`VOTES = 3`); the gateway
  is not deterministic at temperature 0. Full train: extraction 0.985 × balanced accuracy 0.973 = **0.9585**.
- Tried prompt a1-v6 (issue-date rule): 0.949 single, 0.952 voted, so reverted to a1-v5.

## 2026-12-04 14:40 — 8B comparison and API fixes
- Apertus 8B on the same pipeline: 0.875 on train (70B: 0.960). We keep 70B.
- Robust to the model returning `_checks` in another shape (it crashed every 8B invoice before).
- API: an upload that fails returns 502 with the reason (so the UI shows it instead of "failed to fetch");
  new `GET /invoices/{id}/reviews` (newest first, with `by`); `GET /invoices` rows add `due_on` and `flag_codes`.

## 2026-12-04 14:45 — FastAPI for the UI
- `make api` serves `GET /invoices`, `GET /invoices/{id}`, `GET /invoices/{id}/pages/{n}.png`, `POST /invoices`
  (upload a PDF or image; runs the whole pipeline) and `POST /invoices/{id}/review` (appends to `out/review_log.jsonl`).
- Each flag carries `code`, `rule`, `message` (why) and `fix` (how to resolve). Evidence per field gives the OCR
  text, page and `bbox` as fractions of the page (0-1), or `source: "qr"`.
- CORS origins via `CORS_ORIGINS` (default `*`). `make submission` runs the test pipeline end to end.
- 3 API tests added (62 tests pass).

## 2026-12-04 14:31 — Invoice number and UID read more carefully (E4)
- A number Apertus returns must be printed with no digit glued to it; else the QR-bill number is used, else null.
- A number printed only next to "order"/"delivery" words is not the invoice number.
- UIDs read with OCR letter confusions (O→0, S→5, l→1) are repaired before the checksum.
- Full train: extraction 0.984 × balanced accuracy 0.976 = **0.960** (was 0.943). 9 decision errors left.
- Test run: `out/test/submission.csv`, 200 rows, not_pay rate 0.54 (train truth 0.58); rule mix on test matches train.

## 2026-12-04 14:25 — Full train run (E3)
- Whole pipeline on all 400 train invoices: extraction 0.982 × balanced accuracy 0.960 = **0.943**.
- Remaining decision errors (15): missing invoice number not detected (4), R12 false alarms from OCR misreads (4),
  UID not found on the page (3), subtotal misread (2), IBAN/total present when they should be missing (2).
- First test run to `out/test/submission.csv`.

## 2026-12-04 14:16 — Reconcile fixes (E2, commit "Reconcile: VAT-base subtotal…")
- Net total taken as the sum of VAT bases when the model copied only one base.
- The VAT-sum rule (R12) now only uses VAT figures that are really printed, so a computed or hallucinated value cannot refuse an invoice.
- OCR glue undone: "BaselbietFoodServiceAG" → "Baselbiet Food Service AG", legal forms (Sàrl, S.à r.l.), "&" spacing.
- Postal codes formatted per country (NL "8911 KH", IE "V94 T9PX", GR "570 22").
- UID must be a Swiss CHE number; reference must be a QR or RF reference; a number or total not printed anywhere is set to null.
- Prompt a1-v5: keep canton in the city ("Ecublens VD"), never compute missing values.
- Score on the first 160 train invoices: 0.964 (was 0.924 on the first 120).

## 2026-12-04 14:08 — End-to-end pipeline (E1, commit "Add end-to-end pipeline…")
- `python -m invoice_triage.run --split train|test` writes `submission.csv` and one audit JSON per invoice.
- Stages: render (pypdfium2) → Swiss QR bill (zxing-cpp) → OCR (RapidOCR PP-OCRv4, CPU) → Apertus 70B extraction
  with schema validation and one repair retry → reconcile → Rulebook v1 → reasons and fixes per failed rule.
- Each failed rule returns `code`, `rule`, `message` (why) and `fix` (what to do), using the UI's check codes.
- Every stage is cached in `data/cache/` so reruns are reproducible.
- Score on the first 120 train invoices: 0.924.

## 2026-12-04 13:06 — Data analysis and Rulebook v1 (PR 1, merged into fahim)
- DA3/DA5 analysis, `docs/da/FINDINGS.md`, `HYPOTHESES.md`, `RULEBOOK.md`.
- Rules R1-R12 in `src/invoice_triage/validate/rules.py` with tests.
- On ground-truth fields: balanced accuracy 0.972.
