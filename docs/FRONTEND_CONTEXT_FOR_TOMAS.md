# Frontend context for Tomas: connect the PDF/A-3 export and the human corrections

Written 5 Dec 2026 ~13:30 Basel by the backend side (Alaa's session). Everything below was checked against
`Hack-Apertus-Basel/frontend` branch `tomas` at `519219c` and the backend branch `claude/pdfa3-human-edits` (`724025a`).

## 1. Goal
1. When a reviewer edits a field, the edit goes to the backend, which re-runs the rulebook on the corrected fields.
2. The invoice detail page can download a **Factur-X PDF/A-3** whose embedded XML carries the corrected values, and a **reconstructed invoice PDF** drawn from those values with a regenerated Swiss QR bill.
3. The "Digital invoice" view and the export use the same corrected values.

Do not touch `main` of either repo. Work on branch `tomas` and open a PR, as your CLAUDE.md says.

## 2. What you already have (do not rebuild)
- `src/components/export/ExtractedPanel.tsx`, `FieldDetail.tsx`: field editing (`recordField(...)`).
- `src/lib/field-audit.ts`: edit history in localStorage (`paytime.field-audit.v1`). Keep it as the offline copy.
- `src/components/export/DigitalInvoice.tsx`: the invoice redrawn as HTML from the current, possibly edited, fields.
- `src/components/export/ExportDialog.tsx`: JSON and UBL download; blocked while `fieldEdits` is true ("not revalidated").
- `src/lib/reviews.ts` and `src/data/api/client.ts`: confirm / override review and the API client (`API_BASE_URL` from `VITE_API_BASE_URL`; empty means demo data only).
- `src/data/api/map.ts`: maps the backend result to the UI `Invoice`. It sets `lines: []`.

## 3. Backend contract (new `/layers` routes)
Run the backend from branch `claude/pdfa3-human-edits` (it contains PR #47):

```bash
uvicorn invoice_triage.demo_app:app --port 8000      # all main routes still work
VITE_API_BASE_URL=http://localhost:8000 npm run dev  # CORS allows any origin by default
```

| Call | Body | Answer |
|---|---|---|
| `POST /layers/invoices/{id}/edits` | `{"field": "<backend path>", "value": <string or number>, "reviewer": "<name>"}` | `201 {"id", "locked": {path: value, ...}, "at"}` |
| `GET /layers/invoices/{id}/edits` | | `{"locked": {path: value}}` |
| `GET /layers/invoices/{id}/invoice.json` | | corrected invoice: `extraction`, `decision` (`pay`/`not_pay`), `reason`, `reason_codes`, `flags[]` (`code`, `rule`, `severity`, `message`, `fix`), `needs_human`, `corrections` (list of corrected paths), `evidence`, `payment` |
| `GET /layers/invoices/{id}/facturx.pdf` | | `application/pdf` (PDF/A-3 + embedded XML); `409 {"detail": "..."}` when the VAT split needs a person |
| `GET /layers/invoices/{id}/reconstructed.pdf` | | **the redrawn invoice** as PDF/A-3: a clean page drawn from the corrected values (supplier, buyer, every line when lines are reconciled, VAT per rate, totals) plus a Swiss QR bill payment part whose QR code is generated from the same values, with the Factur-X XML inside. `409 {"detail"}` when the data cannot make a valid Factur-X |
| `GET /layers/export/submission.csv?split=test` | | the **Kaggle file**: header `id,extraction,disposition`, `extraction` is the JSON string, `disposition` is `pay` or `not_pay`. Pipeline answers only: corrections are never applied here |
| `GET /layers/ledger.csv?split=test` | | the accounting ledger, one row per invoice, **paid and refused**, with corrections applied (29 columns: fields, decision, reason codes, flags, evidence, models, reviewer, payment status) |
| `GET /layers/ledger.xlsx?split=test` | | the same ledger as an Excel sheet: bold header, filter, frozen header row, amounts as numbers, decision cell green (pay) or red (not_pay) |
| `POST /layers/invoices/{id}/approve` | `{"reviewer": "<name>"}` | simulated approval; `409` on a hard block |

Field names: send the **backend path**.

| Frontend `FieldKey` | Backend path |
|---|---|
| `invoice.number` | `number` |
| `invoice.issue_date` | `issued_on` (YYYY-MM-DD) |
| `invoice.due_date` | `due_on` (YYYY-MM-DD) |
| `invoice.currency` | `currency` |
| `supplier.name` | `issuer.name` |
| `supplier.uid` | `issuer.uid` |
| `supplier.address.street` | `issuer.address.street` |
| `supplier.address.house_number` | `issuer.address.house_number` |
| `supplier.address.postal_code` | `issuer.address.zip` |
| `supplier.address.city` | `issuer.address.city` |
| `supplier.address.country` | `issuer.address.country` |
| `amounts.subtotal` | `subtotal` (number) |
| `amounts.total` | `total` (number) |
| `payment.iban` | `payment.iban` |
| `payment.reference` | `payment.reference` |

Rules the backend enforces, so the UI must not fight them:
- A correction re-runs the rulebook. A hard block found on what the invoice printed (blacklisted vendor, already paid, injection flag) **stays** after an edit. Do not offer a way around it.
- Edits are never read by the Kaggle submission path. Only these `/layers` routes read them.
- `409` from `facturx.pdf` is a normal answer: show its `detail` text to the clerk.

## 4. Tasks (in this order)
1. **Key mapping.** Add `src/data/api/layers.ts` with `FIELD_PATH: Record<FieldKey, string>` (the table above) and typed calls `postEdit`, `getEdits`, `getCorrectedInvoice`, `facturxUrl(id)`. Reuse `call()` from `client.ts`. Add a vitest that checks every `FieldKey` has a path.
2. **Send edits.** In `ExtractedPanel.tsx`, after `recordField(...)` succeeds locally, also call `postEdit` when `API_BASE_URL` is set. Keep the local audit as the source of the history. A failed post must not lose the local edit: show a small "not saved to the backend" note on that field.
3. **Revalidate.** After a saved edit, call `getCorrectedInvoice(id)` and show its `flags` and `decision` where the validation checks are shown today. When it returns, lift the "not revalidated" block in `ExportDialog` (`fieldEdits`) for that invoice. If the call fails, keep the block.
4. **Factur-X button.** In `ExportDialog`, add "Download Factur-X (PDF/A-3)" next to JSON and XML. It fetches `facturxUrl(id)`, saves `facturx-<id>.pdf`, and on `409` shows the `detail`. Hide it when `API_BASE_URL` is empty (offline mode must still work).
5. **Digital view.** `DigitalInvoice` already reads the edited fields. When `getCorrectedInvoice` is available, show a "Corrected by <reviewer>" note and mark the corrected fields (`corrections`). Do not add invoice lines yet; `map.ts` has none.
6. **Reconstructed invoice in the UI.** Add a third view next to "Original" and "Digital": "Reconstructed PDF". It shows `reconstructed.pdf` for the invoice (an `<iframe>` or `<object>` on a blob URL from `fetch`, so a `409` can show its `detail` text instead) with a "Download PDF/A-3" button. Re-fetch it after every saved edit so the QR code, VAT and totals follow the corrections. Label it "Reconstructed from corrected data, not the original" (the page itself says so). Keep it hidden offline.
7. **Export all.** On the list page add "Export all" with three downloads: `submission.csv` (Kaggle format), `ledger.csv` and `ledger.xlsx`, all from the routes above with `split=all` (test, train and uploaded invoices; the Kaggle file uses `split=test`). Fetch as a blob and save with the file name from the table; show a short error if the call fails. These include refused invoices, unlike the per-invoice export, which only offers `pay`. Say next to the buttons what each file is for: the Kaggle file is what the pipeline answered; the ledger is what a person reviewed. Hidden offline.
8. **Docs.** Add a short entry to `CHANGELOG.md` and the new calls to `docs/api-contract.md`.

## 5. Rules for this repo
- Offline first: with `VITE_API_BASE_URL` empty, the app must behave as it does now (mock data, no `/layers` calls).
- No calls to external services or CDNs from the browser; no secrets in git.
- No new dependency without asking. No code copied from other products.
- Accessible, plain wording for an accounts-payable clerk; every field keeps its evidence and flags visible.
- Before you push: `npm run lint`, `npm test`, `npm run build`.

## 6. Known gaps (not your job now)
- `facturx.pdf` keeps the original page image (only its XML carries the corrections); `reconstructed.pdf` is the redrawn page. The redrawn page is a picture, so its text is not selectable; the data are in the XML.
- Lines appear on the redrawn page and in the XML only when line items were extracted and reconcile with the totals (`run_layers --lines`); otherwise it says "Line items: see the original document" and shows VAT from the totals when they fit one Swiss rate.
- The QR code is drawn only when the data make a valid Swiss QR bill (CH/LI IBAN, matching reference type); otherwise the page says why.
- `/invoices/{id}` carries no invoice lines yet, so `DigitalInvoice` says "See Original for line items"; `reconstructed.pdf` has them when extracted.
- The code freeze (11:00) has passed: treat this as demo work, not part of the submitted file.
