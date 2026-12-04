# Run out/train (120 invoices)

## Field errors

| field | wrong | rate |
|---|---|---|
| issuer.address | 15 | 12% |
| issuer.name | 10 | 8% |
| subtotal | 6 | 5% |
| issued_on | 4 | 3% |
| payment.iban | 2 | 2% |
| due_on | 2 | 2% |
| issuer.uid | 1 | 1% |
| total | 1 | 1% |
| currency | 1 | 1% |
| payment.reference | 1 | 1% |

## Decision errors

| id | truth | predicted | cause | wrong fields | rules fired | rules on GT |
|---|---|---|---|---|---|---|
| doc-04916c5389a0 | pay | not_pay | wrong extraction | ['subtotal'] | ['R11', 'R12'] | [] |
| doc-15407651d6ed | not_pay | pay | rule gap | ['issuer.name'] | [] | [] |
| doc-16d52538f5be | pay | not_pay | wrong extraction | [] | ['R12'] | [] |
| doc-20e7bc33e139 | pay | not_pay | wrong extraction | ['payment.reference', 'subtotal'] | ['R11', 'R12'] | [] |
| doc-31a9e4663d56 | pay | not_pay | wrong extraction | ['subtotal'] | ['R11', 'R12'] | [] |
| doc-4f1c284b18e1 | pay | not_pay | wrong extraction | ['issuer.name'] | ['R12'] | [] |
