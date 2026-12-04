# Experiment log

One row per change. Numbers are out-of-sample (fixed-seed folds on train), never measured on examples used in prompts.
Leaderboard score = extraction x decision. Keep failure cases for every row in `experiments/failures/`.

| # | Date/time | Change | Model | Extraction | Decision (bal. acc.) | Product | Commit | Notes |
|---|-----------|--------|-------|-----------|----------------------|---------|--------|-------|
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
