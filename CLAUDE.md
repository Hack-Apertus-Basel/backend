# Instructions for Claude Code in this repo

Project: Hack Apertus Basel, Artificialy case "To Pay, or Not to Pay". Read `README.md`, `docs/PLAN.md`,
`challenge_description.md`, `CONTRIBUTING.md` and `utils/` before changing anything.

## Rules
- Work on a branch `<your-name>/<topic>`, never on `main`. Open a pull request.
- Apertus v1.5 (via `LLM_NAME`, `LLM_BASE_URL`, `LLM_API_KEY`) does the core AI task. Never call a closed API.
  Open-weights OCR/QR helpers are allowed. Keep a list of every model used (technical report requirement).
- Plain code for everything checkable (checksums, arithmetic, database lookups). Test it first.
- Do not copy code from earlier events or other products. If the user asks you to, stop and ask.
- No secrets, tokens, real data or model weights in git. Do not edit template files' names or locations.
- Every change that could move a score: run `make test`, run the local fold score, add a row to `experiments/RESULTS.md`.
- Ask before adding a non-open-source dependency or doing anything irreversible (force-push, deleting branches).

## Commands
`make install`, `make test`, `make lint`, `make format`, `make download-data`, `make score PREDICTIONS=...`.

## Scoring facts
Leaderboard = extraction score x balanced accuracy of pay/not_pay. Field weights sum to 26: IBAN, total, currency,
reference, issuer name, invoice number = 3 each; due date, issuer UID, address = 2 each; issue date, subtotal = 1 each.
Extraction is judged against what is printed (a wrong printed total is the right extraction).

## Style
Short status updates: what changed, the new score, what is next.
