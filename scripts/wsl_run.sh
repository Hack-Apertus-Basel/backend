#!/usr/bin/env bash
# Run main's pipeline plus the upgrade layers on the 200 test invoices, on WSL Ubuntu 24.04.
# Branch only: nothing is merged or pushed to main. Usage:  scripts/wsl_run.sh <step>
#   setup            install uv and the dependencies
#   data             download the Kaggle data and the Nemotron readings (needs the tokens in .env)
#   ocr <hf-model>   optional: run one Hugging Face OCR model locally on data/test (GPU if WSL has one, else slow CPU)
#   main             main's pipeline, unchanged: OCR + Apertus API + rules -> out/test/submission.csv
#   layers           upgrade layers on top: guard, printed check, line items, ledger, PDF/A-3 -> out/test/layers/
#   all              setup, data, main, layers
set -euo pipefail
cd "$(dirname "$0")/.."
export PATH="$HOME/.local/bin:$PATH"
step="${1:-help}"

need_env() { grep -q "^$1=." .env 2>/dev/null || { echo "Add $1=... to .env first (see .env.example)"; exit 1; }; }

case "$step" in
  setup)
    sudo apt-get update -y && sudo apt-get install -y curl git unzip libgl1 libglib2.0-0
    command -v uv >/dev/null || curl -LsSf https://astral.sh/uv/install.sh | sh
    uv sync
    [ -f .env ] || { cp .env.example .env; echo "Created .env. Fill LLM_API_KEY (Keera), HF_TOKEN, and set LLM_NAME=apertus-v1-5-70b"; } ;;
  data)
    need_env HF_TOKEN
    [ -d data/test ] || make download-data           # needs KAGGLE_API_TOKEN exported (kaggle.com account)
    python3 -m uv run scripts/nemotron/launch.py --download   # Nemotron readings (Reazul's private dataset: needs access)
    ls data/test | wc -l ;;
  ocr)
    model="${2:?give a model id, e.g. zai-org/GLM-OCR}"
    OCR_LOCAL=1 uv run scripts/ocr_models/job.py "$model" test 0 1 "${@:3}" ;;
  main)
    need_env LLM_API_KEY
    uv run python -m invoice_triage.run --split test --nvidia --workers 4 ;;
  layers)
    need_env LLM_API_KEY
    uv run python -m invoice_triage.run_layers --split test --lines --pdfa3 ;;
  all)
    "$0" setup; "$0" data; "$0" main; "$0" layers ;;
  *) sed -n 2,11p "$0" ;;
esac
