# Experiment log

One row per change. Numbers are out-of-sample (fixed-seed folds on train), never measured on examples used in prompts.
Leaderboard score = extraction x decision. Keep failure cases for every row in `experiments/failures/`.

| # | Date/time | Change | Model | Extraction | Decision (bal. acc.) | Product | Commit | Notes |
|---|-----------|--------|-------|-----------|----------------------|---------|--------|-------|
| DA5 | 2026-12-04 13:06 UTC | Rulebook v1 (R1-R11) on GROUND-TRUTH extractions, no model | none | 1.000 (GT) | 0.972 | 0.972 | this PR | Decision ceiling with a perfect reader; 13 residue all need R12 (printed VAT lines). docs/da/05_rulebook.md |
| E1 | 2026-12-04 14:08 UTC | Pipeline v1: RapidOCR + QR bill + Apertus 70B (prompt a1-v4) + reconcile + Rulebook v1 (R1-R12) | apertus-v1-5-70b | 0.978 | 0.945 | 0.924 | fahim | first 120 train invoices (sorted ids), no few-shot, train names excluded from spelling table. Errors: docs/da/runs/train.md |
| E2 | 2026-12-04 14:16 UTC | + subtotal from VAT bases, R12 only on printed VAT figures, spaces/legal forms/zip formats restored, CHE-only UID, QR/RF-only reference, drop unprinted number/total (prompt a1-v5) | apertus-v1-5-70b | 0.989 | 0.975 | 0.964 | fahim | first 160 train ids (sorted). E1 on the same 160 not rerun; E1 was 0.924 on first 120 |
| E3 | 2026-12-04 14:25 UTC | E2 pipeline on ALL 400 train invoices | apertus-v1-5-70b | 0.982 | 0.960 | 0.943 | fahim | full train; errors in docs/da/runs/train.md |
| E4 | 2026-12-04 14:31 UTC | + printed-number check (no glued digits, QR fallback, order numbers dropped), OCR-letter UID repair | apertus-v1-5-70b | 0.984 | 0.976 | 0.960 | fahim | full train; test not_pay rate 0.54 |
| E5 | 2026-12-04 14:39 UTC | E4 pipeline with Apertus 8B instead of 70B | apertus-v1-5-8b | 0.949 | 0.922 | 0.875 | fahim | 70B stays (0.960). Also fixed a crash when the model returns _checks as a list |
| E6a | 2026-12-04 14:55 UTC | prompt a1-v6 (issue-date rule), single reading | apertus-v1-5-70b | | | 0.949 | fahim | reverted |
| E6b | 2026-12-04 15:00 UTC | a1-v6 with 3 readings voted per field | apertus-v1-5-70b | | | 0.952 | fahim | reverted |
| E6 | 2026-12-04 15:05 UTC | E4 (prompt a1-v5) with 3 readings voted per field | apertus-v1-5-70b | 0.985 | 0.973 | 0.9585 | fahim | current; ~same as E4 (0.960) but less run-to-run noise; 10 decision errors, mostly R11/R12 from OCR misreads |
| E7 | 2026-12-04 17:15 UTC | E6 + NVIDIA Nemotron Parse 2.0 text as a second reading in the Apertus prompt (`--nvidia`) | apertus-v1-5-70b + nvidia/NVIDIA-Nemotron-Parse-2.0 | 0.987 | 0.977 | 0.9647 | fahim | 358 train ids (E6 on the same 358: 0.9625). Test: submission_E7_nvidia_ffd2898.csv, not_pay 0.54, 7 decisions differ from E4 |
| E7-full | 2026-12-04 17:46 UTC | E7 on ALL 400 train invoices | apertus-v1-5-70b + nvidia/NVIDIA-Nemotron-Parse-2.0 | 0.988 | 0.977 | 0.9646 | fahim | full train; E6 full was 0.9585 |
| E8 | 2026-12-04 19:05 UTC | E7 + printed-spelling repairs in reconcile: data typos kept as printed (doubled/swapped letters seen >=2x in literal OCR), accents from NVIDIA text, IBAN OCR look-alike repair (unique mod-97 variant, or registry IBAN when only look-alike chars differ), RF refs never taken as IBAN, RF reference completed across lines, house number removed from street | apertus-v1-5-70b + nvidia/NVIDIA-Nemotron-Parse-2.0 | 0.994 | 0.985 | 0.9789 | fahim | full train, no new LLM calls (cache). Test: submission_E8.csv, not_pay 0.53 |
| E9 | 2026-12-04 19:10 UTC | E8 + R12 fires when VAT lines add up to the total but the printed net does not match them; VAT figures for R12 must be printed per OCR and NVIDIA; UID with a bad check digit fixed to the one-digit variant that matches the literal OCR digits | apertus-v1-5-70b + nvidia/NVIDIA-Nemotron-Parse-2.0 | 0.994 | 0.993 | 0.9871 | fahim | full train; 3 decision errors left. Tried and reverted: skip R12 when net + rate x base = total (missed 5 true refusals, 0.9762) |
| E10 | 2026-12-04 19:12 UTC | E9 + issue date not a delivery/order date (printed "City, date" / "Belegdatum" wins), currency = the only currency printed (or QR), "Lieferung Nr." is not the invoice number, RF reference completed from either reader | apertus-v1-5-70b + nvidia/NVIDIA-Nemotron-Parse-2.0 | 0.997 | 0.995 | 0.9916 | fahim | full train; 2 decision errors left. Test decisions unchanged vs E9 |
| E10-public | 2026-12-04 19:30 UTC | E10 submitted to Kaggle | | | | 0.9668 public | fahim | 3rd place; train 0.9916, so test differs |
| E11 | 2026-12-04 19:40 UTC | E10 + VAT bases must be printed per both readers too (OCR read 58799.10 for 58199.10); a reading that fails to parse never wins the vote, and if all fail, more readings | apertus-v1-5-70b + nvidia/NVIDIA-Nemotron-Parse-2.0 | 0.997 | 0.995 | 0.9916 | fahim | train unchanged; test: 1 false refusal removed, 1 empty extraction (doc-3a8668e72202) recovered |
| E12 | 2026-12-04 19:42 UTC | E11 + UID candidates also from the NVIDIA text (RapidOCR missed a printed CHE UID); a total that is not printed falls back to another reading's printed total | apertus-v1-5-70b + nvidia/NVIDIA-Nemotron-Parse-2.0 | 0.997 | 0.995 | 0.9916 | fahim | train unchanged; test: Shannon Telecom invoice now pays (UID in registry), one total fixed |
| E12-public | 2026-12-04 20:10 UTC | E12 submitted to Kaggle | | | | 0.9777 public | fahim | up from 0.9668 (E10) |
| E13 | 2026-12-04 20:15 UTC | E12 + legal form 'Sàrl' kept when the NVIDIA text prints Särl/Sårl/Sârl; invalid IBAN replaced by a valid one within 2 edits printed by either reader | apertus-v1-5-70b + nvidia/NVIDIA-Nemotron-Parse-2.0 | 0.997 | 0.995 | 0.9916 | fahim | train unchanged; test: 4 names fixed, no decision changes |
| E13-public | 2026-12-04 20:18 UTC | E13 submitted to Kaggle | | | | 0.97763 public | fahim | slightly below E12 (0.97769): 'Särl' is printed on those invoices. Sàrl normalisation reverted; code output = E12 again (IBAN close match kept, changes nothing on test) |
| QR1 | 2026-12-04 22:40 UTC | QR-bill retry ladder (#24): when the 200 DPI pass finds no SPC payload, retry the payment-slip crop and the page at 200/300/400 DPI with GlobalHistogram, denoise, CLAHE and Otsu variants, then 90/180/270 rotations; audit records `qr_attempt` | zxing-cpp (no model) | | | | aria/qr-retry | Train: QR bills decoded 235/235 before and after, all still on the first pass (no regressions). Degraded stress set (5 degradations x 235 QR pages): 555/1175 (47%) -> 779/1175 (66%). Added time only on invoices without a QR bill: mean 2.2 s, max 5.1 s (165 invoices); 0 s on the 235 with one. OpenCV WeChat fallback tried: 0 extra decodes, +10 s per miss, not kept. No LLM rerun: the scored fields cannot change on train |
| E14 | 2026-12-04 23:20 UTC | Same-vendor few-shot layout hints (`--fewshot`, fs1, #32): OCR lines where 1-2 other-fold train invoices of the same vendor print number, dates, amounts, reference | apertus-v1-5-70b | 0.9820 (0.9837 without) | 0.9483 (0.9605) | 0.9312 (0.9449) | PR #38 | train fold 0 (sha256(id)%5, 79 invoices), no --nvidia in either arm; 50 got hints. Net -1 decision: subtotal taken from wrong line (doc-7b470b39f6e5), number filled where none printed (doc-efc6d632b300); one number recovered (doc-f6d6c07ae533). Kept off by default |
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
