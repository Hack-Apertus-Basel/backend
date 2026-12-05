# Technical report — To Pay, or Not to Pay: an invoice desk where Apertus reads and code checks, [placeholder]

- **Challenge partner:** Artificialy
- **Challenge:** To Pay, or Not to Pay, that is the question
- **Event:** Hack Apertus Basel, 4-5 December 2026
- **Team:** [placeholder] — Tomas Strnadel, Daria Horica, Reazul Islam Fahim, Alaa TAHAREDDINE-SALATHE
- **Repository:** https://github.com/Hack-Apertus-Basel/backend — submitted commit: `main` at `ffdc799` plus this report (pull request #48)
- **Demo:** demo video submitted with the entry
- **Kaggle public score:** 0.97769 (file E12, submitted 2026-12-04 20:10 UTC). Selected for the private board: E12 (0.97769) and E13 (0.97763), the two best public files.

## 1. Summary

Elsinore Research AG receives invoices as PDFs, scans and phone photos in German, French, Italian and English. For each invoice our pipeline returns the printed fields as JSON and decides `pay` or `not_pay`. The design is one sentence: **Apertus reads, plain code checks, a human decides.**

Apertus v1.5 70B turns the OCR text of one invoice into the schema fields (3 votes, temperature 0). Everything that can be checked is checked by code: IBAN, UID and reference checksums, VAT arithmetic, and lookups in the company database. The pay / not_pay decision is made by a rulebook of 12 rules (R1-R12) on the extracted fields: an invoice is paid only when no rule fails. We did not hand the decision to a model, because the 400 labelled invoices show that every refusal is a planted defect with a nameable cause (section 4), and a checkable rule is more reliable and auditable than a model's opinion.

**Result.** The only out-of-sample number we have is the Kaggle public leaderboard (about half of the 200 test invoices): **0.97769** (extraction × balanced accuracy). On the 400 train invoices the same configuration scores 0.9914 (extraction 0.9965 × decision 0.9949; 0.9916 in `experiments/RESULTS.md`, a rounding difference between two scoring runs), but our rules and normalisers were developed on those invoices, so that number is **in-sample** and is not an estimate of test performance. The gap between the two (1.4 points) is the honest size of what we fit to train. With the same pipeline on all of train, Apertus 8B scored 0.875 against 0.960 for the 70B (E5 vs E4), so the submitted configuration uses the 70B. On fold 0 (80 invoices, held out from model and fine-tuning choices but **not** from the rules) the 70B scores 0.9987 against 0.9322 for the base 8B through the same gateway.

## 2. Architecture

```
PDF / scan / photo
  -> ingest: render pages (pypdfium2, 200 dpi), read the text layer when there is one
  -> Swiss QR bill: decode with zxing-cpp, parse the SPC payload (IBAN, amount, currency, reference)
  -> readers: RapidOCR (CPU) + NVIDIA Nemotron Parse 2.0 (text and layout only)
  -> Apertus 70B extraction: schema JSON, 3 votes combined field by field, prompt a1-v5
  -> reconcile: Swiss amounts, month-name dates, IBAN/UID repairs, "printed" checks
  -> rulebook R1-R12 against elsinore.sqlite (plain code)  ->  pay / not_pay + failed rules
  -> explain: fixed text per rule (what is wrong, evidence, how to fix)
  -> submission.csv (id, extraction, disposition) + one audit JSON per invoice
```

Apertus does the core AI step (reading the text into fields). The OCR and parse models only transcribe text and layout; they never extract fields and never decide. The rulebook, the checksums and the database are plain code with unit tests.

### Layer by layer: what each one does, what we tested, why we kept it

| Layer | Code | What we tested | Outcome |
|---|---|---|---|
| Ingest | `ingest/` (pypdfium2, 200 dpi) | 600 PDFs: 540 have no text layer | render every page; use the text layer only when present |
| QR bill | `qr/` (zxing-cpp) | decodes on 107 of 200 test invoices | IBAN, amount and reference as a cross-check |
| Readers | `ocr/` RapidOCR + Nemotron Parse 2.0 | bake-off on 32 train photos (below) | two readers; a third (GLM-OCR) did not pay for its time |
| Extraction | `extract/` Apertus 70B, 3 votes, prompt a1-v5 | 8B vs 70B, 1 vs 3 votes, prompt variants | 70B, 3 votes (E5, E6) |
| Reconcile | `normalise/` | Swiss amounts, month-name dates, IBAN/UID repairs, printed-value check | largest single gain after the 3 votes (E8-E10) |
| Rules | `validate/` R1-R12 | each rule against the 400 labels | 0.972 decision ceiling on gold fields |
| Explain, report | `report/` | fixed text per rule, audit JSON per invoice | every refusal has a stated cause |

### Target architecture (mandatory)

The submitted configuration is deployable as **(c) sovereign Swiss cloud**: Apertus 70B is served by the CSCS / Keera gateway in Switzerland, and every other component is open-weights or open-source and runs on our own machine. It is also deployable as **(a) on-premise** with Apertus 8B served locally (Q4 needs about 4.5 GB), at a measured cost in accuracy (E5); an all-GPU run on one A10G (13.8 GB peak, about 1.5 min per invoice) showed the whole pipeline fits on a single on-prem GPU. **We claim (c); (a) is the documented on-prem option.** No closed model or proprietary AI API is called at runtime.

| | Build time (hackathon) | Runtime (deployment) |
|---|---|---|
| Apertus 70B | Keera / CSCS gateway | Keera / CSCS gateway, or own GPU server |
| Apertus 8B | local, and QLoRA experiments on a rented A10G | local |
| OCR | RapidOCR on CPU | same, self-hosted |
| Parse | Nemotron Parse 2.0 on a Hugging Face GPU job (batch, 600 invoices) | self-hosted, same weights, one GPU |
| Company records | `elsinore.sqlite`, local file | local database |

**Disclosure.** For the hackathon the batch Nemotron step ran on a Hugging Face GPU job, so the invoice images left the building for that step. The invoices are fictional, synthetic and public, so no private data was exposed. In a real deployment this step runs on an on-premise GPU server. The Apertus extraction runs through the Swiss gateway; no other service sees the invoice text.

### Guardrails and context restriction

- **Context restriction.** Apertus sees only the OCR and parse text of one invoice, the optional QR payload and the schema. It has no tool: it cannot pay, write to the database or call a service. It never sees the vendor table or the blacklist; those are used only by the rulebook.
- **Output guards (in the scoring path).** The model answer is validated against the JSON schema (types, ISO dates, currency codes). A value that is not printed in the OCR text is returned as null (printed-value check, including a token-level check so digits glued across a page do not count). Checksum and arithmetic rules run on the result. A model answer reaches the CSV only through these.
- **Deterministic decision.** The decision is a function of the checked fields: one failed rule means `not_pay`. In the review demo (PR #47, merged) hard blocks (blacklisted vendor, already paid) cannot be approved past.
- **Input guard (off, outside the scoring path).** A multilingual (DE, FR, IT, EN) injection-pattern guard ran over all 600 train and test readings and found no injected instruction. The classifier `protectai/deberta-v3-base-prompt-injection-v2` (Apache-2.0) labelled every invoice "injection" with score 1.00 in our run, so it is unusable on invoice text and was dropped. The guard is not wired into `submission.csv` (tested). The regex guard has unit tests on synthetic injected text only; we make no claim about its recall on real attacks.
- **Human veto.** A reviewer confirms or overrides each decision; overrides are logged and are never read by the submission path.

## 3. Use of Apertus

| Use | Model | Where |
|---|---|---|
| Field extraction (final) | Apertus v1.5 70B, id `apertus-v1-5-70b`, non-thinking | CSCS via the Keera gateway |
| Local option | Apertus v1.5 8B | local / GPU |
| Fine-tuning | QLoRA on Apertus 8B (experiment) | rented A10G |

**Prompt.** One system prompt with the schema, the rule "as printed" (typos are copied, null when not visible) and extraction hints (UID is CHE-only, reference is a 27-digit QR or RF reference only). Temperature 0, 3 votes, and one repair turn when the JSON does not parse. Prompt `a1-v5`.

**Determinism.** The gateway is not fully deterministic: about 10% of dates varied between live reruns. The pipeline caches every model answer by prompt hash (`data/cache/llm`); rerunning from the cache reproduces the submission file.

**Fine-tuning.** QLoRA (4-bit) on Apertus 8B excluding the held-out fold. Two changes made it fit a 24 GB card: logits are computed only at answer positions, and the 131k-vocabulary embeddings and output head stay in bf16 (peak 18.0 GB to 11.8 GB at step 1). The adapter is **not part of the submission**. No adapter finished before the freeze: QLoRA ran only as a smoke test (39 examples, 2 steps, 14.8 GB peak), and no adapter was scored. The base 8B scored 0.9322 on fold 0 against 0.9987 for the 70B through the same gateway, so the 70B stays the answer model and an adapter would be a local alternative.

## 4. Data

Source: the Kaggle data provided by Artificialy: 400 train invoices with answers, 200 test invoices (no answers), and `elsinore.sqlite` (140 vendors, 20 blacklist entries, 632 paid invoices) with the schemas. All fictional and synthetic. We used nothing else, and the Kaggle files are not in the repository (`/data/` is git-ignored). On the 200 test invoices only 18 have a text layer; 88 are phone photos and 94 are scans, so OCR is the only source of text for 91% of them. Swiss QR bills decode on 107 of the 200.

Train has 168 pay and 232 not_pay. Every refusal has a cause we can name: 169 fail exactly one rule, 50 fail two, none fail three. Analysis in `docs/da/`.

| Rule | Fires when | Refused / fired (train, on gold fields) |
|---|---|---|
| R1 | UID, IBAN or exact name is on the blacklist | 37 / 37 |
| R2, R3 | UID missing; UID check digit wrong | 29 / 29; 11 / 11 |
| R4 | UID not in the vendor table | 87 / 87 |
| R5 | same vendor and number already paid | 31 / 31 |
| R6, R7, R8 | IBAN missing; checksum fails; differs from the registered one | 20 / 20; 10 / 10; 10 / 10 |
| R9, R10 | total missing; number missing | 14 / 14; 8 / 8 |
| R11, R12 | implied VAT rate outside 0-8.15%; printed VAT or sum does not add up | 12 / 12; 10 of 13 residual |

Typos in names, streets or cities, a missing payment reference and zero VAT are **not** refusal reasons. The join is on the UID, never on the name (11 unregistered UIDs print a registered vendor's name), and duplicates are matched on vendor plus number, not date. On gold fields the rulebook gets balanced accuracy 0.972 with no false refusal; of the 13 residual refusals, 10 show a printed VAT inconsistency (R12) and 3 remain unexplained.

## 5. Evaluation procedure

Every change is one row in `experiments/RESULTS.md` with the date, the change, the model, extraction, decision, product and commit. Scoring uses the Kaggle metric (`utils/`). Train numbers use all 400 invoices (the first row uses 120) and are **in-sample for rules and normalisers**; the few-shot layout hints exclude the target invoice's own fold (fixed 5-fold split, `extract/fewshot.py`).

| # | Change | Extraction | Decision | Product | Set |
|---|---|---|---|---|---|
| DA5 | rulebook on gold extraction, no model (ceiling of the rules) | 1.000 | 0.972 | 0.972 | train |
| E1 | RapidOCR + QR + Apertus 70B + reconcile + R1-R12 | 0.978 | 0.945 | 0.924 | first 120 train |
| E2 | printed-VAT subtotal, CHE-only UID, QR/RF-only reference (prompt a1-v5) | 0.989 | 0.975 | 0.964 | first 120 train |
| E3 | E2 on all 400 | 0.982 | 0.960 | 0.943 | train |
| E4 | printed-number check, UID OCR repair | 0.984 | 0.976 | 0.960 | train |
| E5 | E4 with Apertus 8B instead of 70B | 0.949 | 0.922 | 0.875 | train |
| E6 | 3 votes per field | 0.985 | 0.973 | 0.9585 | train |
| E7 | + Nemotron Parse text as a second reading | 0.988 | 0.977 | 0.9646 | train |
| E10 | + spelling repairs, issue-date, currency, RF rules | 0.997 | 0.995 | 0.9916 | train |
| E10-public | E10 on Kaggle | | | 0.9668 | public |
| E12 | + UID from the Nemotron text, unprinted-total fallback | 0.997 | 0.995 | 0.9916 | train |
| E12-public | E12 on Kaggle (**submitted**) | | | **0.97769** | public |
| E16 | feedback loop: a supplier's corrections and reviewer notes reach its next uploaded invoice (OCR memory, prompt examples); API uploads only | unchanged | unchanged | - | batch runs do not use it |

Things we tried and rejected, with the reason in the log: a prompt with an issue-date rule (E6a/b, lower), same-vendor few-shot layout hints (E14, extraction 0.9820 against 0.9837 without), a "Sàrl" normalisation (E13, public 0.97763 against 0.97769: the invoices print "Särl"), and a vision-model reading of the 88 test photos (Qwen3-VL-8B, changed 4 invoices with no clear gain, not submitted). A rulebook against learned models on gold fields (in-sample): decision tree 0.860, logistic regression 0.966, rule list 0.972; we kept the rulebook for transparency.

**What the errors are.** The two remaining wrong decisions on train were rule gaps, not reading errors: a net copied into the total where no total is printed, and a VAT total placed on one rate line. Fixes with unit tests are in pull request #47; with them train is 0.9968 (all 400 decisions right) and none of the 200 test answers change, so the fixes are in-sample and do not move the public score. What remains on train is reading: issuer names that lose an accent or copy a planted typo, dates misread on photos, and a few addresses and UIDs, none of which changes a decision. Why the public score is 1.4 points below train is not established: train is also mostly photos and scans, and the rules were fitted to train, so we read the gap as fitting plus noise on about 100 public invoices.

**Reader bake-off** (32 train photos, share of gold values found in the reader text, month-name dates handled): RapidOCR 86% (total 69%, IBAN 100%), Nemotron Parse 93% (total 97%, IBAN 87%), GLM-OCR 97% (97%, 97%), Nanonets-OCR2-3B 99% (100%, 100%, dropped as too slow). The pair used in the submission, RapidOCR + Nemotron, finds 329 of 334 values (98.5%); adding GLM-OCR or Nanonets finds 334 of 334. Five values on four invoices did not justify new cached prompts. An early reading that RapidOCR's low total score was a format artefact was wrong for amounts (already normalised); the real artefact was month-name dates, which we fixed in the check.

**Combined test of the all-GPU pipeline** (A10G, 12 train invoices: 4 photos, 4 scans, 4 digital PDFs). RapidOCR on CUDA, GLM-OCR and Nemotron read together, then the same 3 votes, repairs, rules and explanation, once with Apertus 70B (gateway) and once with Apertus 8B 4-bit running locally. Result: 12 of 12 decisions right for both; 39 and 40 of 40 fields; 84-205 s per invoice; peak GPU memory 13.8 GB (models 10.9 GB: Nemotron 1.7, GLM-OCR 2.1, Apertus 8B 4-bit 7.2). This is a wiring and speed test on 12 invoices, **not a score**.

**Branch state on train.** `main` at the time of writing scores 0.9893 (3 wrong decisions); `main` merged with the rule-fix branch 0.9947 (1 wrong); the branch with two rule fixes 0.9968, tuned on train and therefore not fresh. The Kaggle file is byte-identical across E12, `main`, the WSL branch and the merge (0 of 200 rows differ), so none of these changes moves the submitted answers. One train decision (doc-387fadd09cf4, glued VAT digits) goes wrong on `main` and is not in the test file.

## 6. Cost, value and deployment

On an A10G (about USD 1 per hour; a10g-large about 1.50) the full three-reader pipeline takes 84-205 s per invoice, too slow for a live upload unless a worker is kept warm; RapidOCR on CPU takes about 20 s. For the live demo we plan a warm GPU worker with fallbacks: after 20 s CPU RapidOCR plus the 70B API, then cached results, then the local 8B. One Apertus 70B call through the gateway takes 5-16 s and one 8B call at 4-bit on an A10G 13-15 s; with 3 votes that is the bulk of the model time per invoice. Tokens per invoice were not measured. The review UI shows each field with its evidence and the failed rules in plain language, so an accounts-payable clerk can confirm or override. Beyond the scored file, pull request #47 adds an invoice-as-Factur-X PDF/A-3 export (validated with veraPDF, KoSIT and Mustang), a ledger CSV and a simulated approve action, all outside the scoring path.

## 7. Limitations

- The rules were mined from the training labels. A defect type that never appears in train would not be caught, and the private half is hidden. 3 of the 13 refusals not explained by the mechanical rules remain unexplained.
- On gold fields the rulebook has no false refusals. With OCR errors a misread digit can break a checksum and refuse a valid invoice; the end-to-end train decision accuracy (0.995) includes this effect.
- The vendor table is partial: IBAN is empty for 72% of vendors, so R8 only applies where one is registered.
- Phone photos are the main risk; extraction is judged on what is printed and we never correct a printed value.
- The gateway varies on about 10% of dates between live runs, so reproducibility relies on the shipped cache, and a rerun of the newest main in our sandbox missed the cache, so a full rerun needs the gateway key.
- Wide error bars: 80 invoices per fold and about 100 public test invoices; differences of a point are within noise.
- Fold 0 is held out from model and fine-tuning choices, not from the rules, which were developed on all 400 train invoices.
- No fine-tuned adapter was scored and none is in the submission; the QLoRA run only shows that the 8B fits a 24 GB card.
- The decision is a rulebook, so Apertus does not decide. We chose this on purpose; a model-made decision would be less reliable here.

## 8. Models used (development and runtime)

| Model / tool | Version | Role | When |
|---|---|---|---|
| Apertus v1.5 70B | `apertus-v1-5-70b` via Keera / CSCS | field extraction | runtime |
| Apertus v1.5 8B | `apertus-v1-5-8b` | local option, QLoRA base | development / runtime option |
| RapidOCR (PP-OCRv4 ONNX) | `rapidocr-onnxruntime` 1.4.4, onnxruntime 1.32.0 | OCR text | runtime |
| NVIDIA Nemotron Parse 2.0 | `nvidia/NVIDIA-Nemotron-Parse-2.0`, licence OpenMDW-1.1 per its model card (licence text not read in full) | text and layout only | runtime (batch, HF GPU job) |
| zxing-cpp, pypdfium2 | 3.2.1, 5.15.2 | QR bill decoding, page rendering (not models) | runtime |
| zai-org/GLM-OCR | | third reader in the GPU pipeline test and bake-off, not in the Kaggle file | development |
| Nanonets-OCR2-3B | | reader bake-off, dropped (too slow) | development |
| Apertus v1.5 8B, 4-bit nf4 | | local run in the GPU pipeline test | development |
| Qwen3-VL-8B-Instruct (Apache-2.0) | | photo-reading experiment, not submitted | development |
| `protectai/deberta-v3-base-prompt-injection-v2` (Apache-2.0) | | tested, scored 1.00 on every invoice, dropped | development |
| Claude Code | | coding assistant, wrote code only | development |

## 9. Reproducibility

- **Hardware:** a Mac laptop, CPU only, for ingest, OCR, reconcile, rules and the API; a WSL machine (8 CPU cores) for score runs; Apertus 70B on the Keera / CSCS gateway; Nemotron Parse, the all-GPU run and the QLoRA smoke test on Hugging Face A10G GPUs (24 GB). The submitted pipeline needs no GPU of its own.
- **Commands:** `make install`, `make download-data` (needs the Kaggle token), `make test` (206 tests pass on `main` at `ffdc799`), then `python -m invoice_triage.ingest.prepare data/test --workers 4` and `python -m invoice_triage.run --split test --nvidia` write `out/test/submission.csv` (the README lists the Nemotron download step). With `data/cache/llm` and the Nemotron text present it reproduces the same file.
- **Settings:** temperature 0, 3 votes, fixed 5-fold split, prompt `a1-v5`, commit hash above.
- **Code provenance:** all code in the scoring path was written during the event; reused helper modules (`docs/donor-provenance.md`) sit outside the scoring path. Reuse was not confirmed by the organisers; the reused modules are listed in `docs/donor-provenance.md` and sit outside the scoring path.

## License

Creative Commons Attribution 4.0 (CC-BY-4.0). Code: Apache-2.0.

## References

- Hack Apertus Basel, Artificialy challenge description and Kaggle competition `hackapertus-artificialy`.
- Swiss Payment Standards and the QR-bill implementation guidelines (SIX).
