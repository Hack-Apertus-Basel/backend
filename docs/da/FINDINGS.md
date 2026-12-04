# Findings

One entry per finding. Numbers are on the ground-truth extractions of the 400 train invoices
(232 not_pay, 168 pay), from `analysis/05_rulebook.py` (`make eda`). CI = 95 % Wilson interval.
Every invoice with its failed rules: `data/derived/train_reasons.csv` (git-ignored, written by `make eda`). Tables: `05_rulebook.md`, `03_db_profile.md`.

### F01: Every refusal in train has a cause we can name; 219 of 232 from the fields alone
- Evidence: Rulebook v1 (R1-R11) on ground-truth fields flags 219/232 not_pay and 0/168 pay.
  Balanced accuracy 0.972 (recall not_pay 0.944, recall pay 1.000); `make score` on GT extraction + v1 decisions = 0.9720.
  The other 13 were opened by eye (F12): 10 show a printed VAT/sum inconsistency, 3 match the same pattern.
- 169 not_pay invoices fail exactly one rule, 50 fail two, none three. Each refusal is one planted defect (plus R4 when the vendor is fake).
- Status: confirmed (Rulebook v1)

### F02: Unknown vendor (UID not in `vendors`) → always refused
- Evidence: 116/116 invoices whose UID is missing or unregistered are not_pay (CI 97-100 %); 87 print a UID that is
  not registered (R4: 87/87, CI 96-100 %). Known UIDs: 116/284 not_pay (41 %).
- Join on UID, not on name: of the 87, 11 carry a registered vendor's exact name and 19 a near-identical one
  (rapidfuzz ≥ 90, e.g. "Tencica Mombelli SA", "Brunner Reapirs AG"): impersonation under a new UID.
  17 unregistered UIDs are printed under 2+ different company names. ids e.g. doc-00aa7906af32, doc-05b4934e1fbb.
- Action: R4. Status: confirmed.

### F03: Missing UID → refused
- Evidence: 29/29 (CI 88-100 %). Most are real vendors (name and IBAN match a registered one) with the UID left off.
  ids e.g. doc-0643b116c8d9, doc-076b3eb93f25. Action: R2. Status: confirmed.

### F04: UID with a wrong mod-11 check digit → refused
- Evidence: 11/11 (CI 74-100 %), e.g. "CHE-130.689.112" for Telecom Bianchi (registered CHE-130.686.112).
  All 11 are also unregistered (R4). ids e.g. doc-2b38d3594adf, doc-5296d84c09d2. Action: R3. Status: confirmed.

### F05: Blacklist (UID, IBAN or exact name) → refused
- Evidence: 37/37 (CI 91-100 %); by UID or IBAN 24/24, the exact name adds 13. Every blacklisted invoice also has an
  unregistered UID: the blacklist and the vendor master never overlap. Reasons in the table: fake_invoice_campaign,
  payment_redirection_attempt, sanctions, litigation_hold, duplicate_entity, ...
  ids e.g. doc-05c851bba2c0, doc-1a672882f85f. Action: R1 (reported first: it is the most useful reason for an auditor).

### F06: Already paid (vendor UID + invoice number in `paid_invoices`) → refused
- Evidence: 31/31 (CI 89-100 %). The ledger total equals the printed total every time; 16 of 31 carry another issue
  date (re-dated resubmission), so the key is vendor + number, not date. ids e.g. doc-10507d245fe4. Action: R5.

### F07: Missing IBAN → refused
- Evidence: 20/20 (CI 84-100 %). ids e.g. doc-2118d0756302. Action: R6.

### F08: IBAN fails ISO 13616 mod-97 → refused
- Evidence: 10/10 (CI 72-100 %), 2 of them also differ from the registered IBAN. ids e.g. doc-176a98f51df8. Action: R7.

### F09: IBAN differs from the registered IBAN → refused (only where the registry has one)
- Evidence: 10/10 (CI 72-100 %). The registry holds an IBAN for 28 % of vendors; where it has none, a new IBAN is
  not by itself a reason. ids e.g. doc-3c7920f2fa82 (Baselbiet Food Service, CH46… instead of CH82…). Action: R8.

### F10: Missing total or missing invoice number → refused
- Evidence: total missing 14/14 (CI 78-100 %); number missing 8/8 (CI 68-100 %). Action: R9, R10.
- Consequence for extraction: null must mean "not printed". An OCR miss that returns null refuses a good invoice.

### F11: Implied VAT rate total/subtotal − 1 outside [0, 8.1 %] → refused
- Evidence: 12/12 (CI 76-100 %): rates like 10.7 %, 24 %, 981 %, or negative. Paid invoices range 0-8.11 %
  (mixed 2.6 %/8.1 % baskets give in-between rates, so only the bounds are a rule). Action: R11, threshold 0.0815.

### F12: Printed arithmetic inconsistency → refused (the whole residue)
- Evidence (DA6, pages read by eye): 10 of the 13 residue invoices print a VAT amount that is not rate × base, a total
  that leaves out the printed VAT, or a net that is not the sum of its VAT bases. Examples: doc-77308ab76207
  (MWST 50.71 on 1950.50 at 8.1 %), doc-a03ee8d1c37b (IVA 14 025,96 printed, total = net), doc-15407651d6ed
  (net 5267.65, VAT bases sum to 5366.65). The other 3 have the same signature (total = net) and were not opened yet.
- Control: a paid zero-VAT invoice (doc-7d02f6fcefbe, Bühler Kurse) prints "MWST 0.00 % … 0.00", consistent. So zero VAT
  is fine; a printed VAT the total ignores is not. Not visible in the 11 scored fields.
- Action: R12. The extractor must also return the printed VAT amount(s) and VAT lines under `_checks` (not scored).
- Status: confirmed on 10, hypothesis on 3.

### F13: Typos in name, street or city are NOT a refusal reason
- Evidence: at registered vendors, name differs from the registry on 31 invoices, city on 18, street on 6: all paid
  (0/31 not_pay, CI 0-11 %). Examples: "Hofer IT Sloutions GmbH", "Vrsoix", "Breittenstrasse".
- Action: never refuse on spelling; extraction must copy typos as printed (they are scored as printed).

### F14: Checks that never fire on train
- Due date before issue date: 0. QR reference with a bad mod-10 digit: 0. ZIP or house number differing from the
  registry: 0. Kept in code as safety checks but not in the rulebook.
