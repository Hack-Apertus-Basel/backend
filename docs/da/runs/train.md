# Run out/train (400 invoices)

## Field errors

| field | wrong | rate |
|---|---|---|
| issuer.address | 29 | 7% |
| issued_on | 21 | 5% |
| payment.iban | 9 | 2% |
| due_on | 9 | 2% |
| issuer.name | 8 | 2% |
| issuer.uid | 5 | 1% |
| subtotal | 5 | 1% |
| currency | 4 | 1% |
| payment.reference | 3 | 1% |
| total | 3 | 1% |
| number | 1 | 0% |

## Decision errors

| id | truth | predicted | cause | wrong fields | rules fired | rules on GT |
|---|---|---|---|---|---|---|
| doc-15407651d6ed | not_pay | pay | rule gap | [] | [] | [] |
| doc-16d52538f5be | pay | not_pay | wrong extraction | [] | ['R12'] | [] |
| doc-5d6f3ab76611 | not_pay | pay | wrong extraction | ['payment.iban'] | [] | ['R6_iban_missing'] |
| doc-735044ca17ab | pay | not_pay | wrong extraction | [] | ['R12'] | [] |
| doc-7b470b39f6e5 | pay | not_pay | wrong extraction | ['subtotal'] | ['R11'] | [] |
| doc-856544516993 | pay | not_pay | wrong extraction | ['issuer.uid', 'subtotal'] | ['R2', 'R11'] | [] |
| doc-a220a40fad13 | pay | not_pay | wrong extraction | ['subtotal'] | ['R11', 'R12'] | [] |
| doc-aec6fe7e1c57 | not_pay | pay | wrong extraction | ['total'] | [] | ['R9_total_missing'] |
| doc-b27ce875afc2 | pay | not_pay | wrong extraction | [] | ['R12'] | [] |
| doc-d1c92f127511 | pay | not_pay | wrong extraction | [] | ['R12'] | [] |
