# Live demo: every new document from the frontend runs on the GPU, the 70B API is only the fallback

For the WSL Claude (GPU job author). Written 5 Dec 2026 ~13:30 Basel. Nothing here touches `submission.csv` or main.

## Where it hooks in
`POST /invoices` in `src/invoice_triage/api/app.py` saves the upload and calls `process(pdf, _records(), None, True)` in
`run.py`, synchronously, with RapidOCR on CPU and Apertus 70B through the Keera API. It writes
`out/uploads/audit/<id>.json`, which the frontend reads. Keep that contract: the frontend must get the same audit JSON.

## Constraint
A Hugging Face job has no inbound port. A cold job takes about 143 s to load the models, then about 85 s per invoice
(measured: 28-100 s readers, 16-21 s for the 70B path, 35-90 s for the 8B path). One job per upload is about 4-5 minutes:
too slow for a live click. So the GPU process must already be running when the upload arrives.

## Design: a warm worker with a queue, and two fallbacks
1. **Primary: one warm GPU worker.** Start one job before the pitch (about $1.5/h). It loads the models once, then loops:
   - take `inbox/<id>.pdf` from the private dataset repo (or a local folder when the worker runs on the demo machine),
   - run the same code as the batch run (RapidOCR on CUDA + GLM-OCR + Nemotron, then main's `process()` with the Apertus 8B 4-bit path),
   - write `outbox/<id>.json` (main's audit format) plus `outbox/<id>.status` (`reading`, `extracting`, `done`, `failed`).
2. **Backend side (new file, e.g. `src/invoice_triage/live/queue.py`, selected by env `PIPELINE_BACKEND=gpu_queue`):**
   `upload_invoice` writes the PDF to `inbox/`, then polls `outbox/<id>.status` every 2 s and returns the audit when it is `done`.
   The frontend already shows a spinner for `POST /invoices` (timeout 240 s); report the status text if the API can carry it.
3. **Fallback 1 (no worker answers within 20 s of the upload, or the status goes `failed`):** run today's path locally:
   CPU RapidOCR + Apertus 70B through Keera (`PIPELINE_BACKEND=api`, the current behaviour). Mark the audit `models` with what actually ran.
4. **Fallback 2:** the cached 200 test audits, so the demo never shows an empty screen.
The audit's `models` list must name the path taken (8B local on GPU, or 70B API) so the demo never claims the wrong one.

## Local 8B
"Run locally" for Apertus means a local OpenAI-compatible server, so `extract_vote` needs no change:
`LLM_BASE_URL=http://localhost:8001/v1 LLM_NAME=<8b model id>`. The worker may call the 8B in-process as the batch run does.
Q4 8B needs about 4.5 GB; the three readers about 6 GB; all fit the 22 GB A10G (measured 10.9 GB loaded).

## Do not claim more than the data shows
- The 12-invoice run is train data and in-sample for the rules. Decisions right for both models there is not evidence that the 8B equals the 70B.
- On the 80 held-out invoices (fold 0) the base 8B scored 0.932 against 0.9987 for the 70B. The report and the pitch use the 70B for accuracy and the 8B for "runs on your own hardware".
- Say plainly in the pitch which path ran during the demo (the audit `models` field shows it).

## Safety and constraints
- Invoice files in `inbox/` and `outbox/` stay in the private dataset repo; delete them after the demo.
- The token goes in the job's secret, never in the repo or the chat.
- Edits and corrections stay in `/layers` (the correction store); the worker never reads them.
- Do not change main. Build this on a branch and open a PR only if asked.

## Order, given about 1 h 30 to the pitch
1. Worker loop plus the `inbox/outbox` convention (about 30 min). Test with one train PDF.
2. `PIPELINE_BACKEND` switch and the 20 s fallback in a new file, with a unit test that the fallback fires.
3. Start the warm worker 20 minutes before the pitch; cancel it right after.
