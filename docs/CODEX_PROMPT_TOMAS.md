# Prompt to paste into Codex (run it inside the `frontend` repo, on branch `tomas`)

Save `FRONTEND_CONTEXT_FOR_TOMAS.md` as `docs/pdfa3-connect.md` in the frontend repo first, so Codex can read it.

```text
You are working in the Hack Apertus Basel invoice-review frontend (Vite, React, TanStack Router, vitest).
Read these first, in order: CLAUDE.md, README.md, docs/api-contract.md, docs/pdfa3-connect.md.
docs/pdfa3-connect.md is the spec for this job. Follow its section 4 (tasks) and section 5 (rules).

Goal: when a reviewer edits an extracted field, send the edit to the backend, show the re-run flags,
and let the clerk download a Factur-X PDF/A-3 whose embedded XML carries the corrected values, and see the invoice
redrawn from those values (lines, VAT, Swiss QR bill) as a PDF.

Work on the current branch `tomas`. Never commit to main. Do not push; show me the diff and the test results.
Work in small steps and stop after each task to tell me what changed and what is next:

1. Add src/data/api/layers.ts: a FIELD_PATH map from every FieldKey (src/data/types.ts) to the backend path
   in the spec, and typed calls postEdit, getEdits, getCorrectedInvoice, facturxUrl, built on call() in
   src/data/api/client.ts. Add a vitest that fails if a FieldKey has no path.
2. In src/components/export/ExtractedPanel.tsx, after recordField(...) succeeds, also post the edit when
   API_BASE_URL is set. A failed post must not lose the local edit (src/lib/field-audit.ts stays the history).
   Show a small "not saved to the backend" note on that field.
3. After a saved edit, call getCorrectedInvoice(id) and show its flags and decision where the validation
   checks are shown today. Lift the "not revalidated" block in ExportDialog for that invoice only when the call
   succeeds; if it fails, keep the block.
4. In ExportDialog add "Download Factur-X (PDF/A-3)" next to the JSON and XML downloads: fetch facturxUrl(id),
   save facturx-<id>.pdf, and on HTTP 409 show the `detail` text. Hide the button when API_BASE_URL is empty.
5. In DigitalInvoice (and the page that hosts it) show "Corrected by <reviewer>" and mark the fields listed in
   `corrections` from getCorrectedInvoice. Do not add invoice lines.
6. Add a third view "Reconstructed PDF" next to Original and Digital on the invoice page: fetch
   GET /layers/invoices/{id}/reconstructed.pdf as a blob and show it in an iframe, with a "Download PDF/A-3" button;
   on HTTP 409 show the `detail` text. Re-fetch after every saved edit. Label it "Reconstructed from corrected data,
   not the original". Hidden when API_BASE_URL is empty.
7. On the list page add "Export all" with three downloads from the spec: submission.csv, ledger.csv and ledger.xlsx
   (GET /layers/export/submission.csv, /layers/ledger.csv, /layers/ledger.xlsx, split=all except the Kaggle
   file which uses split=test). Fetch as blobs, save with those names, show a short error on failure, hide offline.
   They include refused invoices. Explain in one line each what the file is for.
8. Add a CHANGELOG.md entry and document the new calls in docs/api-contract.md.

Hard rules:
- Offline mode must keep working: with VITE_API_BASE_URL empty there are no /layers calls and nothing changes.
- Never offer a way around a hard block (blacklisted vendor, already paid, injection flag); the backend keeps it.
- No new dependencies, no external services or CDNs, no secrets, no code copied from other products.
- Plain, accessible wording for an accounts-payable clerk.
- Run `npm run lint`, `npm test` and `npm run build` before you say a task is done, and report the output.
- If something in the spec does not match the code you find, stop and ask me; do not guess.

To try it against the backend (branch claude/pdfa3-human-edits of Hack-Apertus-Basel/backend):
  uvicorn invoice_triage.demo_app:app --port 8000
  VITE_API_BASE_URL=http://localhost:8000 npm run dev
```
