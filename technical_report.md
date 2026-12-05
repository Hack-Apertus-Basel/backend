# Technical report — To Pay, or Not to Pay: an invoice desk where Apertus reads and code checks, [placeholder]

- **Challenge partner:** Artificialy
- **Challenge:** To Pay, or Not to Pay, that is the question
- **Event:** Hack Apertus Basel, 4-5 December 2026
- **Team:** [placeholder] — Tomas Strnadel, Daria Horica, Reazul Islam Fahim, Alaa TAHAREDDINE-SALATHE
- **Repository:** https://github.com/Hack-Apertus-Basel/backend — commit `df2090d` (`main`, 5 Dec 2026; the E12 submission file came from the same pipeline, later commits change no test decision)
- **Demo:** «FILL: video URL»
- **Kaggle public score:** 0.97769 (file E12, submitted 2026-12-04 20:10 UTC). «FILL: files selected for the private board»

## 1. Summary

Elsinore Research AG receives invoices as PDFs, scans and phone photos in German, French, Italian and English. For each invoice our pipeline returns the printed fields as JSON and decides `pay` or `not_pay`. The design is one sentence: **Apertus reads, plain code checks, a human decides.**

Apertus v1.5 70B turns the OCR text of one invoice into the schema fields (3 votes, temperature 0). Everything that can be checked is checked by code: IBAN, UID and reference checksums, VAT arithmetic, and lookups in the company database. The pay / not_pay decision is made by a rulebook of 12 rules (R1-R12) on the extracted fields: an invoice is paid only when no rule fails. We did not hand the decision to a model, because the 400 labelled invoices show that every refusal is a planted defect with a nameable cause (section 4), and a checkable rule is more reliable and auditable than a model's opinion.

**Result.** The only out-of-sample number we have is the Kaggle public leaderboard (about half of the 200 test invoices): **0.97769** (extraction × balanced accuracy). On the 400 train invoices the same configuration scores 0.9916 (extraction 0.997, decision 0.995), but our rules and normalisers were developed on those invoices, so that number is **in-sample** and is not an estimate of test performance. The gap between the two (1.4 points) is the honest size of what we fit to train. Apertus 8B instead of 70B scored 0.875 against 0.960 on train at the time of the comparison (E5), so the submitted configuration uses the 70B.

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

### Target architecture (mandatory)

The submitted configuration is deployable as **(c) sovereign Swiss cloud**: Apertus 70B is served by the CSCS / Keera gateway in Switzerland, and every other component is open-weights or open-source and runs on our own machine. It is also deployable as **(a) on-premise** with Apertus 8B served locally (Q4 needs about 4.5 GB), at a measured cost in accuracy (E5), and as **(b) air-gapped** with the 70B weights served by a local OpenAI-compatible server (for example vLLM): the pipeline's only network call is the chat endpoint in `LLM_BASE_URL`, so changing that one variable keeps every invoice, text, answer and decision inside the building. No closed model or proprietary AI API is called at runtime.

![Target deployment: everything inside the on-premises zone](docs/architecture.svg)


| | Build time (hackathon) | Runtime (deployment) |
|---|---|---|
| Apertus 70B | Keera / CSCS gateway | Keera / CSCS gateway, or own GPU server |
| Apertus 8B | local, and QLoRA experiments on a rented A10G | local |
| OCR | RapidOCR on CPU | same, self-hosted |
| Parse | Nemotron Parse 2.0 on a Hugging Face GPU job (batch, 600 invoices) | self-hosted, same weights, one GPU |
| Company records | `elsinore.sqlite`, local file | local database |
| Python packages, RapidOCR weights | PyPI (`uv.lock`), or a local wheel mirror | none (installed, CPU) |
| Zefix company register | none | review UI only (vendor name or UID), never in the decision; `ZEFIX_ENABLED=false` turns it off |

**Disclosure.** For the hackathon the batch Nemotron step ran on a Hugging Face GPU job, so the invoice images left the building for that step. The invoices are fictional, synthetic and public, so no private data was exposed. In a real deployment this step runs on an on-premise GPU server. The Apertus extraction runs through the Swiss gateway; no other service sees the invoice text.

### Guardrails and context restriction

- **Context restriction.** Apertus sees only the OCR and parse text of one invoice, the optional QR payload and the schema. It has no tool: it cannot pay, write to the database or call a service. It never sees the vendor table or the blacklist; those are used only by the rulebook.
- **Output guards (in the scoring path).** The model answer is validated against the JSON schema (types, ISO dates, currency codes). A value that is not printed in the OCR text is returned as null (printed-value check, including a token-level check so digits glued across a page do not count). Checksum and arithmetic rules run on the result. A model answer reaches the CSV only through these.
- **Deterministic decision.** The decision is a function of the checked fields: one failed rule means `not_pay`. In the review demo (PR #47) hard blocks (blacklisted vendor, already paid, injection flag) cannot be approved past.
- **Input guard (outside the scoring path).** A multilingual (DE, FR, IT, EN) injection-pattern guard and an optional classifier (`protectai/deberta-v3-base-prompt-injection-v2`, Apache-2.0) are in pull request #47 (open, not merged at the time of writing) as a review flag. We scored all 600 train and test readings: the pattern guard found no injected instruction, so on this data the guard can only add alarms, and it is not wired into `submission.csv`. The regex guard is covered by unit tests with synthetic injected text; the classifier was not evaluated beyond that.
- **Human veto.** A reviewer confirms or overrides each decision; overrides are logged and are never read by the submission path.

## 3. Use of Apertus

| Use | Model | Where |
|---|---|---|
| Field extraction (final) | Apertus v1.5 70B, id `apertus-v1-5-70b`, non-thinking | CSCS via the Keera gateway |
| Local option | Apertus v1.5 8B | local / GPU |
| Fine-tuning | QLoRA on Apertus 8B (experiment) | rented A10G |

**Prompt.** One system prompt with the schema, the rule "as printed" (typos are copied, null when not visible) and extraction hints (UID is CHE-only, reference is a 27-digit QR or RF reference only). Temperature 0, 3 votes, and one repair turn when the JSON does not parse. Prompt `a1-v5`.

**Determinism.** The gateway is not fully deterministic: about 10% of dates varied between live reruns. The pipeline caches every model answer by prompt hash (`data/cache/llm`); rerunning from the cache reproduces the submission file.

**Fine-tuning.** QLoRA (4-bit) on Apertus 8B excluding the held-out fold. Two changes made it fit a 24 GB card: logits are computed only at answer positions, and the 131k-vocabulary embeddings and output head stay in bf16 (peak 18.0 GB to 11.8 GB at step 1). The adapter is **not part of the submission**. No adapter result is recorded in `experiments/RESULTS.md`. «FILL: adapter result on fold 0, if one finished» The base 8B scored 0.932 on fold 0 against 0.9987 for the 70B in the same run, so the 70B stays the answer model and an adapter would be a local alternative.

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

Typos in names, streets or cities, a missing payment reference and zero VAT are **not** refusal reasons. The join is on the UID, never on the name (11 unregistered UIDs print a registered vendor's name), and duplicates are matched on vendor plus number, not date. On gold fields the rulebook gets balanced accuracy 0.972 with no false refusal; the 13 residual refusals all show a printed VAT inconsistency (R12).

## 5. Evaluation procedure

Every change is one row in `experiments/RESULTS.md` with the date, the change, the model, extraction, decision, product and commit. Scoring uses the Kaggle metric (`utils/`). Train numbers use all 400 invoices (the first row uses 120) and are **in-sample for rules and normalisers**; the few-shot layout hints exclude the target invoice's own fold (fixed 5-fold split, `extract/fewshot.py`).

| # | Change | Extraction | Decision | Product | Set |
|---|---|---|---|---|---|
| DA5 | rulebook on gold extraction, no model (ceiling of the rules) | 1.000 | 0.972 | 0.972 | train |
| E1 | RapidOCR + QR + Apertus 70B + reconcile + R1-R12 | 0.978 | 0.945 | 0.924 | first 120 train |
| E2 | printed-VAT subtotal, CHE-only UID, QR/RF-only reference (prompt a1-v5) | 0.989 | 0.975 | 0.964 | first 120 train |
| E3 | E2 on all 400 | 0.982 | 0.960 | 0.943 | train |
| E5 | E4 with Apertus 8B instead of 70B | 0.949 | 0.922 | 0.875 | train |
| E6 | 3 votes per field | 0.985 | 0.973 | 0.9585 | train |
| E7 | + Nemotron Parse text as a second reading | 0.988 | 0.977 | 0.9646 | train |
| E10 | + spelling repairs, issue-date, currency, RF rules | 0.997 | 0.995 | 0.9916 | train |
| E10-public | E10 on Kaggle | | | 0.9668 | public |
| E12 | + UID from the Nemotron text, unprinted-total fallback | 0.997 | 0.995 | 0.9916 | train |
| E12-public | E12 on Kaggle (**submitted**) | | | **0.97769** | public |

Things we tried and rejected, with the reason in the log: a prompt with an issue-date rule (E6a/b, lower), same-vendor few-shot layout hints (E14, extraction 0.9820 against 0.9837 without), a "Sàrl" normalisation (E13, public 0.97763 against 0.97769: the invoices print "Särl"), and a vision-model reading of the 88 test photos (Qwen3-VL-8B, changed 4 invoices with no clear gain, not submitted). A rulebook against learned models on gold fields (in-sample): decision tree 0.860, logistic regression 0.966, rule list 0.972; we kept the rulebook for transparency.

**What the errors are.** The two remaining wrong decisions on train were rule gaps, not reading errors: a net copied into the total where no total is printed, and a VAT total placed on one rate line. Fixes with unit tests are in pull request #47; with them train is 0.9968 (all 400 decisions right) and none of the 200 test answers change, so the fixes are in-sample and do not move the public score. What remains on train is reading: issuer names that lose an accent or copy a planted typo, dates misread on photos, and a few addresses and UIDs, none of which changes a decision. Why the public score is 1.4 points below train is not established: train is also mostly photos and scans, and the rules were fitted to train, so we read the gap as fitting plus noise on about 100 public invoices.

**Reader bake-off** (32 train photos, share of gold values found in the reader text): RapidOCR + Nemotron (used) 329 / 334 (98.5%); adding Nanonets-OCR2-3B or GLM-OCR 334 / 334. Five values on four invoices did not justify new cached prompts. The metric understates the readers where the gold form differs from the printed one.

## 6. Cost, value and deployment

On an A10G, GLM-OCR plus Nemotron Parse took about 17-20 s per page for photos, scans and digital PDFs (all four models loaded: 67-194 s per invoice, too slow for a live upload without a dedicated server). RapidOCR on CPU takes about 20 s per invoice. We did not measure Apertus tokens or latency per invoice; the answer cache means a rerun of all 400 train invoices takes about 16 s on a laptop. Nemotron Parse on Hugging Face a10g-small jobs costs USD 1 per GPU hour. The review UI shows each field with its evidence and the failed rules in plain language, so an accounts-payable clerk can confirm or override. Beyond the scored file, pull request #47 adds an invoice-as-Factur-X PDF/A-3 export (validated with veraPDF, KoSIT and Mustang), a ledger CSV and a simulated approve action, all outside the scoring path.

## 7. Limitations

- The rules were mined from the training labels. A defect type that never appears in train would not be caught, and the private half is hidden. 3 of the 13 refusals not explained by the mechanical rules remain unexplained.
- On gold fields the rulebook has no false refusals. With OCR errors a misread digit can break a checksum and refuse a valid invoice; the end-to-end train decision accuracy (0.995) includes this effect.
- The vendor table is partial: IBAN is empty for 72% of vendors, so R8 only applies where one is registered.
- Phone photos are the main risk; extraction is judged on what is printed and we never correct a printed value.
- The gateway varies on about 10% of dates between live runs, so reproducibility relies on the shipped cache, and a rerun of the newest main in our sandbox missed the cache, so a full rerun needs the gateway key.
- Wide error bars: 80 invoices per fold and about 100 public test invoices; differences of a point are within noise.
- The decision is a rulebook, so Apertus does not decide. We chose this on purpose; a model-made decision would be less reliable here.

## 8. Models used (development and runtime)

| Model / tool | Version | Role | When |
|---|---|---|---|
| Apertus v1.5 70B | `apertus-v1-5-70b` via Keera / CSCS | field extraction | runtime |
| Apertus v1.5 8B | `apertus-v1-5-8b` | local option, QLoRA base | development / runtime option |
| RapidOCR (PP-OCRv4 ONNX) | `rapidocr-onnxruntime` 1.4.4, onnxruntime 1.32.0 | OCR text | runtime |
| NVIDIA Nemotron Parse 2.0 | `nvidia/NVIDIA-Nemotron-Parse-2.0`, licence OpenMDW-1.1 per its model card (licence text not read in full) | text and layout only | runtime (batch, HF GPU job) |
| zxing-cpp, pypdfium2 | 3.2.1, 5.15.2 | QR bill decoding, page rendering (not models) | runtime |
| GLM-OCR, Nanonets-OCR2-3B | | reader bake-off | development |
| Qwen3-VL-8B-Instruct (Apache-2.0) | | photo-reading experiment, not submitted | development |
| `protectai/deberta-v3-base-prompt-injection-v2` (Apache-2.0) | | optional injection flag, outside the scoring path (PR #47) | development / demo |
| Claude Code (Anthropic), Claude Opus 5.5 | Dec 2026 | coding assistant, wrote code only; never called by the pipeline | development |

## 9. Reproducibility

- **Hardware:** a Mac laptop, CPU only, for ingest, OCR, reconcile, rules and the API; Apertus 70B on the Keera / CSCS gateway; Nemotron Parse on Hugging Face a10g-small GPU jobs; the QLoRA experiments ran on an A10G (24 GB). The submitted pipeline needs no GPU of its own.
- **Commands:** `make install`, `make download-data` (needs the Kaggle token), `make test` (94 tests pass on `df2090d`), then `python -m invoice_triage.ingest.prepare data/test --workers 4` and `python -m invoice_triage.run --split test --nvidia` write `out/test/submission.csv` (the README lists the Nemotron download step). With `data/cache/llm` and the Nemotron text present it reproduces the same file.
- **Settings:** temperature 0, 3 votes, fixed 5-fold split, prompt `a1-v5`, commit hash above.
- **Code provenance:** all pipeline code was written during the event; helper modules adopted from earlier work of team members are listed in `docs/donor-provenance.md` (in PR #47, open). «FILL: organisers' answer on reuse, if any»

## License

Creative Commons Attribution 4.0 (CC-BY-4.0). Code: Apache-2.0.

## References

- Hack Apertus Basel, Artificialy challenge description and Kaggle competition `hackapertus-artificialy`.
- Swiss Payment Standards and the QR-bill implementation guidelines (SIX).
- Swiss AI Initiative, Apertus v1.5 model cards, huggingface.co/swiss-ai.
- NVIDIA, Nemotron Parse 2.0 model card, huggingface.co/nvidia/NVIDIA-Nemotron-Parse-2.0.
- RapidOCR (github.com/RapidAI/RapidOCR); zxing-cpp (github.com/zxing-cpp/zxing-cpp).
- Team documents: `experiments/RESULTS.md`, `docs/da/RULEBOOK.md`, `docs/da/05_rulebook.md`, `docs/da/10_nvidia_vs_ocr.md`.
