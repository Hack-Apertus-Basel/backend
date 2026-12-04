# Architecture (draft, update as built)

```
PDF/scan/photo -> ingest (render, deskew) -> qr (Swiss QR bill) -> ocr (open weights)
              -> extract (Apertus, schema JSON, evidence) -> normalise
              -> validate (plain code: checksums, VAT, database) -> decide -> report (submission.csv)
                                                                    eval: folds, scorer, failures
```
Runtime dependencies: Apertus endpoint (Keera/CSCS, Swiss; or local 8B for the offline demo), OCR and QR libraries (open source),
`elsinore.sqlite` (local file). Nothing else leaves the machine. Build-time versus runtime dependencies go in the technical report.

## Stage contracts
- `extract` returns `utils.models.InvoiceExtraction` (null when not printed).
- `validate` returns a list of named flags, each with evidence (field, value, reason).
- `decide` returns `pay` or `not_pay` plus the triggered flags. Always returns a decision.
- `report` writes `submission.csv` (`id`, `extraction` JSON, `disposition`) and an audit file per invoice.

## Models used (technical report requirement)
| Where | Model/tool | Version | Purpose |
|---|---|---|---|
| runtime | Apertus v1.5 8B / 70B | | extraction, reasons |
| runtime | OCR engine (TBD) | | text and positions |
| runtime | QR decoder (TBD) | | Swiss QR bill |
| development | Claude Code (coding assistant) | | writes code only |
