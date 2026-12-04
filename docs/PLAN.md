# Plan

Deadline: Sat 5 Dec 14:30.

## Phases
1. Setup (Fri afternoon): Kaggle data, Keera test (models, tool calls, vision?), database inspection, baseline row.
2. Data analysis: what explains `not_pay` (hidden UID, vendor not in table, blacklist, duplicates, bad checksums, VAT mismatch, missing fields)?
3. Parsers and validators, then the decision model on the flags. First Kaggle submission early.
4. Improve the weakest field and document type; 8B versus 70B; dry run from a clean clone.
5. Sat morning: freeze code at 11:00; report, video, deck, public repo, final CSV; pick 2 Kaggle submissions.

## Open questions
- Artificialy (Discord): empty vendor rows, patched fields, what is a legit vendor, duplicates, required fields, VAT mismatch, QR versus text.
- Organisers: may we reuse our own earlier Apache-2.0 code? (assume no)
- Does the Keera gateway serve vision input? Otherwise open-source OCR first.
