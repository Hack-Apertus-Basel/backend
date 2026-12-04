# Contributing (team of four, one repo, no one pushes to main)

## Branch and pull request
1. `git checkout main && git pull`
2. `git checkout -b <your-name>/<short-topic>` (for example `daria/qr-decoder`)
3. Work, commit small. Run `make lint test` before every push.
4. `git push -u origin <branch>` and open a pull request into `main` using the template.
5. One teammate reviews (read the diff, run it). Squash-merge. Delete the branch.
6. If your change moves a score, add a row to `experiments/RESULTS.md` in the same pull request.

Keep branches short (hours, not days). Rebase or merge `main` often. Do not edit the same file as a teammate
at the same time: say in the team chat which module you take.

## Hard rules (hackathon rules; breaking one can disqualify the team)
- The core AI task is done by Apertus v1.5. Open-weights helpers (OCR, QR) are fine. **No closed model in the pipeline.**
- Coding assistants (Claude Code) may write code only. They are listed in the technical report with every other model.
- **Built during this event.** Do not paste code from earlier hackathons or from other products. If unsure, ask first.
- No secrets in git (`.env`, tokens, Kaggle token). No real client data. No model weights in git.
- No manual edits of predictions. `submission.csv` must come from one command.

## Code standards
- Python 3.12+, `uv`, `ruff` (`make lint`, `make format`), `pytest` (`make test`).
- Validators and normalisers get unit tests first. Pure functions where possible.
- Never rename or move template files (`utils/`, `README.md`, `technical_report.md`, `challenge_description.md`, `LICENSE`).

## Commit messages
Short imperative first line (`Add IBAN mod-97 check`). If a Claude Code session wrote the commit, keep the attribution
lines it adds.
