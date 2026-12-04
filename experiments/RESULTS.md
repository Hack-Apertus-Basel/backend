# Experiment log

One row per change. Numbers are out-of-sample (fixed-seed folds on train), never measured on examples used in prompts.
Leaderboard score = extraction x decision. Keep failure cases for every row in `experiments/failures/`.

| # | Date/time | Change | Model | Extraction | Decision (bal. acc.) | Product | Commit | Notes |
|---|-----------|--------|-------|-----------|----------------------|---------|--------|-------|
| DA5 | 2026-12-04 13:06 UTC | Rulebook v1 (R1-R11) on GROUND-TRUTH extractions, no model | none | 1.000 (GT) | 0.972 | 0.972 | this PR | Decision ceiling with a perfect reader; 13 residue all need R12 (printed VAT lines). docs/da/05_rulebook.md |
| E1 | 2026-12-04 14:08 UTC | Pipeline v1: RapidOCR + QR bill + Apertus 70B (prompt a1-v4) + reconcile + Rulebook v1 (R1-R12) | apertus-v1-5-70b | 0.978 | 0.945 | 0.924 | fahim | first 120 train invoices (sorted ids), no few-shot, train names excluded from spelling table. Errors: docs/da/runs/train.md |
| E2 | 2026-12-04 14:16 UTC | + subtotal from VAT bases, R12 only on printed VAT figures, spaces/legal forms/zip formats restored, CHE-only UID, QR/RF-only reference, drop unprinted number/total (prompt a1-v5) | apertus-v1-5-70b | 0.989 | 0.975 | 0.964 | fahim | first 160 train ids (sorted). E1 on the same 160 not rerun; E1 was 0.924 on first 120 |
| 0 | | Keera test: models list, 8B and 70B call, image input? | | n/a | n/a | n/a | | |
| 1 | | Baseline: OCR + Apertus 8B, no validators | apertus-v1-5-8b | | | | | |
| 2 | | + parsers (QR bill, Swiss numbers, dates, IBAN/UID checks) | | | | | | |
| 3 | | + database validators (vendor, blacklist, duplicates) | | | | | | |
| 4 | | + decision model on validator flags | | | | | | |
| 5 | | 70B instead of 8B | apertus-v1-5-70b | | | | | |
| 6 | | + few-shot examples from train folds | | | | | | |

## Kaggle public leaderboard submissions
| Date/time | File/commit | Public score | Selected for private? |
|-----------|-------------|--------------|-----------------------|
