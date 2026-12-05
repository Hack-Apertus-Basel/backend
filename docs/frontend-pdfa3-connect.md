# Connecting the frontend to the PDF/A-3 output and the human corrections

For Tomas. Backend routes are in `src/invoice_triage/demo_app.py` (PR #47 and the branch that adds the corrections).
Start the demo server with `uvicorn invoice_triage.demo_app:app` instead of `api.app:app`; every main route still works.

## What the frontend already has (tomas branch, 5 Dec 12:55)
- Field editing in `ExtractedPanel` / `FieldDetail`; the edit history lives in the browser (`lib/field-audit.ts`, localStorage).
- A "Digital invoice reconstruction" toggle (`DigitalInvoice.tsx`) that draws the invoice as HTML from the current, possibly edited, fields.
- A confirm / override review (`lib/reviews.ts`) posted to `POST /invoices/{id}/review`.
- Export dialog: JSON and UBL 2.1, built in the browser; blocked while fields are edited and "not revalidated".

## What to call
| When | Call | Result |
|---|---|---|
| A reviewer saves a field edit | `POST /layers/invoices/{id}/edits` body `{field, value, reviewer}` | stored and locked; `locked` lists every corrected field |
| After the edit, to show the effect | `GET /layers/invoices/{id}/invoice.json` | extraction with the corrections pinned in, decision and flags re-run by the rulebook, `corrections` lists the corrected fields |
| "Download Factur-X (PDF/A-3)" | `GET /layers/invoices/{id}/facturx.pdf` | the PDF/A-3 with the corrected data as embedded XML; `409` with a message when the VAT split needs a person |
| Ledger for accounting | `GET /layers/ledger.csv?split=test` | one row per invoice |
| The human "pay" click | `POST /layers/invoices/{id}/approve` body `{reviewer}` | simulated; `409` on a hard block |

Field names: send the backend path, not the frontend key.

| Frontend key | Backend path |
|---|---|
| invoice.number / issue_date / due_date / currency | number / issued_on / due_on / currency |
| supplier.name / uid | issuer.name / issuer.uid |
| supplier.address.street / house_number / postal_code / city / country | issuer.address.street / house_number / zip / city / country |
| amounts.subtotal / total | subtotal / total |
| payment.iban / reference | payment.iban / payment.reference |

## Rules the backend enforces
- A correction re-runs the rulebook. A hard block found on what the invoice printed (blacklisted vendor, already paid, injection flag) stays even when an edit would clear it: a correction fixes a misread value, it is not a way around a block.
- The scored `submission.csv` never reads these edits. The route that builds the PDF/A-3 does.

## Known gaps
- The visible page of the PDF/A-3 is still the original image (flattened); only the embedded XML carries the corrections. A visible page redrawn from the corrected fields (what `DigitalInvoice` shows) needs a PDF drawing library; none is installed (reportlab, BSD, would do).
- `map.ts` sets `lines: []`, so `DigitalInvoice` says "See Original for line items". The backend can return lines (`extract/lines.py`, `--lines`); not wired into `/invoices/{id}`.
- Edits are only in the browser until the frontend posts them to `/layers/invoices/{id}/edits`.
