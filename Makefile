.PHONY: help uv install download-data lint format test score eda api submission
export PATH := $(HOME)/.local/bin:$(PATH)
COMPETITION ?= hackapertus-artificialy
GROUND_TRUTHS ?= data/train.csv
PREDICTIONS ?= train_submission.csv
ONLY_SUBMITTED ?= false

help: # list the commands
	@awk -F ':.*# ' '/^[a-z-]+:.*# /{printf "%-14s %s\n", $$1, $$2}' Makefile

uv: # install uv, unless it is there
	@command -v uv > /dev/null || curl -LsSf https://astral.sh/uv/install.sh | sh

install: uv # install the dependencies into .venv
	uv sync

download-data: # download the data of the competition from Kaggle into data/
	uv run kaggle competitions download $(COMPETITION) -p data
	uv run python -m zipfile -e data/$(COMPETITION).zip data
	rm data/$(COMPETITION).zip

lint: # check the code with ruff
	uv run ruff check

format: # format the code with ruff
	uv run ruff format

test: # run the tests of utils/, and yours if you add them to tests/
	uv run pytest tests

score: # score your train PREDICTIONS, against train's GROUND_TRUTHS; ONLY_SUBMITTED=true leaves out the invoices you did not predict
	uv run python -m utils.score "$(PREDICTIONS)" "$(GROUND_TRUTHS)" $(if $(filter true,$(ONLY_SUBMITTED)),--only-submitted)

eda: # run the data analysis scripts (Part 3 playbook) and write docs/da/
	uv run python -m analysis.05_rulebook

api: # serve the triage API for the UI on port 8000 (reads out/*/audit)
	uv run uvicorn invoice_triage.api.app:app --host 0.0.0.0 --port 8000

submission: # the whole pipeline on data/test -> out/test/submission.csv
	uv run python -m invoice_triage.ingest.prepare data/test --workers 4
	uv run python -m invoice_triage.run --split test --nvidia
