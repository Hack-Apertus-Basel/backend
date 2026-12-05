# Local demo plan: MacBook Air M4, 16 GB, all models local

Status: **plan, not tested.** Model names, sizes and dates come from Hugging Face listings
pasted by the team. Quality on invoices, licences, language coverage and Apple Silicon support
are not confirmed, and Hugging Face is blocked in the cloud session, so the bake-off must run
on the Mac. Run **one model at a time**; Apertus 8B at 4-bit takes about 4.5 GB.

## Layers

| Layer | Candidates | Notes |
|---|---|---|
| Page reading (OCR) | `datalab-to/surya-ocr-2.5-gguf` (0.6B), `ggml-org/GLM-OCR-GGUF` (0.9B), `openbmb/MiniCPM-OCR-1.0-gguf` (0.8B) | Small enough to sit beside Apertus 8B |
| Layout and parse | `ggml-org/dots.ocr-GGUF` (2B), `ggml-org/DeepSeek-OCR-GGUF` (3B), `unsloth/Nanonets-OCR-s-GGUF` (3B) | GGUF builds should run through llama.cpp on a Mac |
| Cross-check | RapidOCR (already in the backend) | Disagreement with the vision reader on IBAN, total, UID or reference becomes a review flag |
| Extraction and decision | Apertus 8B local; 70B on Keera | The core task; the vision models never do this |
| Input guard | `meta-llama/Llama-Prompt-Guard-2-86M` + regex guard (`guard/ocr_guard.py`) | Classifier runs on OCR text; Meta-gated, someone must accept the licence |

Skip: Arabic and Thai OCR variants, the 5B models (chandra, OCRia), `Llama-Guard-3-8B` (too big),
and `Horizon-Labs/prompt-injection-guard-base` (day-old model of unknown origin, supply-chain risk).
`Llama-Guard-3-1B` fits but targets harmful content, not instructions hidden in invoices.

## Rules

- Vision models only transcribe text and layout. They never extract fields or decide
  (same for Nemotron Parse), or we break the Apertus-must-do-the-task rule.
- Every model goes in the technical report with version and role.
- Strongest guardrail is after the model: the value must be printed in the OCR text
  (`eval/printed.py`), pass schema and database checks, and an injection flag forces `not_pay`.

## Fine-tuning

LoRA on Apertus 8B on a 16 GB Mac is tight; do not plan the demo around it. Use the Hugging Face
GPU job path from the backend, with one fixed held-out split first (five fold trainings are too
expensive).

## Bake-off (run on the Mac)

1. Same train sample for every candidate, split by clean PDF, scan and phone photo
   (540 of 600 PDFs have no text layer, so OCR decides most of the score).
2. Score exact match on IBAN, total, UID, number and reference against `data/train.csv`.
3. Record speed per page on the M4 and peak memory.
4. One row per model in `experiments/RESULTS.md`. Pick the best reader per document type.

## Four local models on the 16 GB Mac (decision: all local, no data leaves the laptop)

| Role | Pick to test first | Rough size at 4-bit | Notes |
| --- | --- | --- | --- |
| OCR reader | GLM-OCR 0.9B (GGUF) or Qwen3-VL-8B for phone photos | 1 GB / about 5 GB | Transcribes only. Qwen3-VL-8B was tried hosted on 23 train photos (see experiments/RESULTS.md); locally it must be re-scored. |
| Parser (layout) | dots.ocr 2B or Nanonets-OCR-s 3B (GGUF) | 2 to 3 GB | Stands in for Nemotron Parse, which needs an NVIDIA GPU and cannot run on the Mac. |
| Apertus (fine-tuned) | Apertus 8B, LoRA from the gold JSON | about 4.5 GB | Extracts and decides. Fine-tune only if the 8B gap to the 70B justifies it. |
| Guard | Llama-Prompt-Guard-2-86M plus the regex guard | under 0.5 GB | A classifier on OCR text, not a chat LLM. Meta-gated licence. A small chat LLM as guard is possible but unvetted. |

Memory: everything resident would be about 9 to 13 GB, too much beside macOS. Run it as stages instead:
(1) guard and OCR reader, then the parser, over all pages and write the text to disk, unloading each;
(2) load Apertus alone and extract and decide. Peak is then the largest single model, not the sum.
Not tested: the numbers above are estimates; measure peak memory and seconds per page on the M4.
Runtime must not call Hugging Face's hosted router (images would leave the machine); hosted runs are for development only.

## Demo fallback

Keep cached pipeline outputs for the 600 invoices so the UI still works if a model is slow or
the laptop runs out of memory. The cache holds real model outputs; it does not replace the pipeline.

## Open items

- Reuse risk: no organiser has confirmed that earlier-event code may be reused, and the
  submission ticks "own work built during this event". The ported pieces are small (box helpers,
  injection patterns). Get an answer on Discord, or rewrite them; list provenance in the report
  either way (`docs/donor-provenance.md`).
- Process: open a pull request from `upgrade/layers` into `main`, and have Fahim pull `main`.
