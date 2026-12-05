# Apertus 8B QLoRA: plan and adoption rule (written 2026-12-05 ~01:15 CET, BEFORE any held-out number)

## Data
- Train: train.csv invoices outside fold 0 (eval/folds.py, k=5, seed 0). Fold 0 (80 invoices: 33 pay, 47 not_pay) is never in training.
- Input: the pipeline's own prompt (extract/apertus.py SYSTEM + build_user_prompt: RapidOCR, PDF text layer,
  Nemotron Parse 2.0, Swiss QR payload), prompt version a1-v5. Same text the 70B gets.
- Target: the gold fields from train.csv for every scored field (gold always wins).
  `_checks` (printed VAT lines, read by rules R11/R12) is not in train.csv, so it is taken from the 70B's own
  train run, only where the 70B read subtotal and total exactly as gold; otherwise `_checks` is {}.
  => Part of the training signal (the VAT lines) is distilled from Apertus 70B. State this in the report.
- Dropped: an example whose gold iban/total/number/uid/reference is not visible in any reading (eval/printed.py).
- Masked (no loss): gold issued_on/subtotal/issuer.name not visible in the readings. Nothing is ever set to null.

## Training
- swiss-ai/Apertus-v1.5-8B (Apertus1p5ForConditionalGeneration), 4-bit NF4 base, LoRA r=16 on the language
  model's q/k/v/o/up/down (192 layers, 39.8M params), 2 epochs, lr 2e-4, grad accumulation 8, max 8192 tokens.
- One HF a10g-small (24 GB). Smoke test 2026-12-05: peak 14.8 GB incl. the 8,013-token example, 0 skipped.
- Memory fixes needed on 24 GB: (1) logits only at the answer positions; (2) embeddings and output head kept
  bf16 (peft's prepare_model_for_kbit_training upcasts them to fp32: 131k vocab, ~2 GB each).
- The HF GPU is development only. Runtime: local 8B (or the Keera endpoint for the 70B).

## Scoring (fold 0, 80 invoices, same prompts, same reconcile + rules R1-R12)
- 70B (Keera, 3 votes) vs base 8B (Keera, 3 votes) vs 8B+adapter (HF job, same 4-bit base as training, 3 variants).
- eval/error_list.py (official utils.metric scorer: extraction x balanced accuracy, per field, per document type)
  and eval/grounding.py (share of output values visible in the readings; nulls for printed values).

## Adoption rule (fixed now)
A. Use the adapter as the LOCAL / on-prem model if ALL hold on fold 0:
   - leaderboard product within 0.02 of the 70B, OR at least 0.05 above the base 8B;
   - grounded share not lower than the base 8B's, and "null although printed" not higher;
   - no document type (photo/scan/digital) where it is clearly worse than the base 8B in the error list.
B. Replace the 70B in submission.csv only if the adapter is >= the 70B on fold 0 AND makes no more wrong
   decisions than the 70B there. Otherwise E12 (70B) stays the submission.
C. 80 invoices is noisy: a difference of 1-2 invoices is not a result. Report counts, not only rates.
D. Time box: decision at 08:00; any step slipping past 06:30 triggers a re-plan. The smoke adapter
   (ALAADDIN1001AI/apertus-8b-invoice-lora-smoke) is never scored and will be deleted.
E. If the adapter scores worse than training loss suggests, rerun inference once in bf16 vs 4-bit before
   concluding (base-precision mismatch check).
