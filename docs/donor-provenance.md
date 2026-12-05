# Provenance of reused code

Part of this branch is **pre-existing 1001 AI Labs work, reused**. It was not written during
this event. The source is the private repo `1001AILabs/raven-donor` @ `e95753c`, which holds
copies of code from `raven-mcp`, `OG-RAVEN` and `hack-backend` (hash table in that repo's
`PROVENANCE.md`). The team decided to reuse it; the organisers have not confirmed the reuse
rule, so this is recorded here for the technical report and the submission form.

## Reused from the donor repo

| File here | Donor file | Changes |
|---|---|---|
| `src/invoice_triage/guard/input_guard.py` | `guard/input_guard.py` | formatting only (ruff); patterns and logic unchanged |
| `src/invoice_triage/provenance.py` | `ocr/provenance.py` | formatting and modern typing (ruff); logic unchanged |
| `src/invoice_triage/ocr/boxes.py` | `ocr/boxes.py` | `boxes_to_lines` renamed `merge_lines`; the engine-calling `ocr_page` removed |
| `tests/input_guard_test.py` | `tests/test_input_guard.py` | import path only, then ruff fixes |
| `tests/boxes_test.py` | `tests/test_boxes.py` | import path and rename, then ruff fixes |
| `tests/provenance_test.py` | `tests/test_provenance.py` | import path, then ruff fixes |

## Written new for this project

| File | Purpose |
|---|---|
| `src/invoice_triage/guard/ocr_guard.py` + `tests/ocr_guard_test.py` | German, French and Italian injection patterns and decision-steering patterns, run on OCR text |
| `src/invoice_triage/eval/folds.py` + `tests/folds_test.py` | fixed stratified 5-fold split |
| `src/invoice_triage/eval/printed.py` + `tests/printed_test.py` | printed-or-null check with whole-token matching; per-field not-found report |

## Not ported on purpose

`local_ocr.py` (Paddle/Tesseract/Qwen tiers), the Factur-X and PDF/A-3 builder, Bexio push,
the Morgiana review gate (to be adapted separately), `nim_client.py`, `model_router.py`.

## Claims

- `ocr_confidence` and box `score` are the engine's confidence in itself, never accuracy.
- The guard is a list of regexes. It is not NeMo Guardrails and no NVIDIA guardrail model runs.
- 540 of the 600 competition PDFs have no text layer, so the guard only sees text after OCR.
- Over the 60 PDFs that do have a text layer, the donor's English patterns matched nothing.
  The false-positive rate on OCR text is not measured yet.


## PDF/A-3 (export/pdfa3.py)

Built on `drafthorse` (Apache-2.0, a pip dependency; its XSD-validated serialiser and attach_xml).
Read only, nothing copied: E-Rechnung REST API (GPL-3, mapping ideas), horstoeko/zugferd (PHP, MIT),
Swiss-Accounting-Integration (GPL-3, ERPNext/Abacus export, not used). Profile is Factur-X BASIC WL
(no invoice lines are extracted). veraPDF 1.28 (flavour 3b) passes all 92 test archives;
the Factur-X 1.09.2 XML passes the ZUGFeRD schema and schematron (KoSIT validator 1.5.0, ferd-net configuration, 78 of 78). Structural checks:
attachments, relationships, XMP part 3 B, OutputIntent, net VAT bases sum to the header.
