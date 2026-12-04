# Run out/train (160 invoices)

## Field errors

| field | wrong | rate |
|---|---|---|
| issuer.address | 12 | 8% |
| issued_on | 7 | 4% |
| payment.iban | 3 | 2% |
| due_on | 3 | 2% |
| issuer.uid | 2 | 1% |
| issuer.name | 2 | 1% |
| payment.reference | 2 | 1% |
| currency | 1 | 1% |

## Decision errors

| id | truth | predicted | cause | wrong fields | rules fired | rules on GT |
|---|---|---|---|---|---|---|
| doc-15407651d6ed | not_pay | pay | rule gap | [] | [] | [] |
| doc-16d52538f5be | pay | not_pay | wrong extraction | [] | ['R12'] | [] |
| doc-5aa970ee5d6d | pay | not_pay | wrong extraction | ['issuer.uid'] | ['R2'] | [] |
| doc-5d6f3ab76611 | not_pay | pay | wrong extraction | ['payment.iban'] | [] | ['R6_iban_missing'] |
