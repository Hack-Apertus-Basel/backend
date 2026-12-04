# Rulebook v1 (from DA5, 4 Dec 2026)

Pay an invoice only when **no** rule below fails. Each rule had **zero paid exceptions** on the 400 train
invoices. Code: `src/invoice_triage/validate/rules.py` (`decide()` returns the disposition and the failed rule ids).
Evidence: `FINDINGS.md`; numbers: `05_rulebook.md`.

| Rule | Plain language | Train evidence (not_pay / fired) | Finding |
|---|---|---|---|
| R1 | The vendor's UID, IBAN or exact name is on the blacklist | 37/37 | F05 |
| R2 | The invoice shows no UID | 29/29 | F03 |
| R3 | The UID's check digit is wrong | 11/11 | F04 |
| R4 | The UID is not in our vendor master (we do not buy from this company) | 87/87 | F02 |
| R5 | We already paid this vendor's invoice with this number | 31/31 | F06 |
| R6 | The invoice shows no IBAN | 20/20 | F07 |
| R7 | The IBAN's check digits are wrong | 10/10 | F08 |
| R8 | We have an IBAN on file for this vendor and the invoice asks to pay another one | 10/10 | F09 |
| R9 | The invoice shows no total | 14/14 | F10 |
| R10 | The invoice shows no invoice number | 8/8 | F10 |
| R11 | Total vs net implies a VAT rate below 0 % or above 8.1 % | 12/12 | F11 |
| R12 | The printed VAT, net and total do not add up (VAT ≠ rate × base, net + VAT ≠ total, lines ≠ net) | 10 seen + 3 likely of the 13 left | F12 |

**Not reasons** (tested and rejected): spelling differences in name, street or city against the registry (all
paid), a missing payment reference, zero VAT on its own.

Score on ground truth: R1-R11 → balanced accuracy **0.972** (219/232 refusals caught, 0/168 paid wrongly refused).
With R12 working, all 232 train refusals have a named cause.

What the pipeline must extract for this to hold on test: UID and IBAN exactly (they drive R1-R8), a true null when a
field is not printed (R2, R6, R9, R10), and, outside the scored schema, the printed VAT amount and VAT lines (R12).
