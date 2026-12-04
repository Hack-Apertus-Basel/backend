# Hypotheses

| H-id | Hypothesis | Test | Result | Status | Finding |
|---|---|---|---|---|---|
| H01 | Unknown vendor (UID not in vendors) is refused | not_pay rate by UID join | 116/116 missing or unregistered | confirmed | F02, F03 |
| H02 | The vendor list is partial, so unknown might still be paid | same | no unknown vendor paid | rejected | F02 |
| H03 | Blacklist hit by UID, IBAN or name is refused | join each key | 37/37 | confirmed | F05 |
| H04 | Already-paid invoice (vendor + number) is refused | join on (vendor_key, number) | 31/31 | confirmed | F06 |
| H05 | Already paid detected by (vendor, total) with a new number | join on total | 6 hits, all already refused for other reasons; one vendor bills 12 500 every month, so false matches | rejected | - |
| H06 | IBAN ≠ registered IBAN is refused | known vendors with a registered IBAN | 10/10 | confirmed | F09 |
| H07 | IBAN / UID checksum failure is refused | mod-97, mod-11 | 10/10, 11/11 | confirmed | F04, F08 |
| H08 | Missing UID / IBAN / total / number is refused | null rate by class | 29/29, 20/20, 14/14, 8/8 | confirmed | F03, F07, F10 |
| H09 | Missing payment reference is refused | null rate by class | 52 paid invoices have none | rejected | F14 |
| H10 | Name misspelled vs registry is a fraud signal | known vendors, name ≠ registry | 0/31 not_pay | rejected | F13 |
| H11 | Name close to a registered vendor but other UID = impersonation | rapidfuzz ≥ 90 on unregistered UIDs | 19 cases, all already caught by R4 | confirmed, no extra rule | F02 |
| H12 | Address (street/city/zip) ≠ registry is refused | known vendors | 0/24 not_pay | rejected | F13 |
| H13 | Implied VAT rate outside [0, 8.1 %] is refused | total/subtotal − 1 | 12/12; paid max 8.11 % | confirmed | F11 |
| H14 | Total = subtotal (zero VAT) is refused | ratio = 0 | 9 not_pay vs 4 paid | rejected as a rule; refined into H15 | F12 |
| H15 | Printed VAT amount ≠ rate × base, or net + VAT ≠ total, is refused | page review of residue | 10/13 seen, 3 same signature | confirmed (needs the VAT lines from OCR) | F12 |
| H16 | Due before issue date is refused | dates | never happens | untestable on train | F14 |
| H17 | QR reference checksum failure is refused | mod-10 | never happens | untestable on train | F14 |
| H18 | Invoice currency differs from the vendor's ledger currency | ledger vs invoice | not run yet | untested | - |
| H19 | Line-item delivery dates outside the billing period | page review | seen on 2 residue pages, also caught by F12 | untested on paid pages | - |
| H20 | Same (UID, number) twice in train is a duplicate | within-train dup | 1 pair (doc-29a041d16b9a, doc-54a7ff6c4f44), both refused for UID reasons | no extra rule | - |
| H21 | Test vendors overlap train vendors | needs OCR of test UIDs | not run yet (DA4) | untested | - |
| H22 | Tampering (patched IBAN/total) or QR-bill vs printed mismatch | DA7 | not run yet; may also explain refusals on test | untested | - |
| H23 | A decision tree / L1 logistic regression beats the rule list | GroupKFold by vendor on the same checks | tree 0.860, L1 0.966 < rules 0.972 | rejected | F01 |
