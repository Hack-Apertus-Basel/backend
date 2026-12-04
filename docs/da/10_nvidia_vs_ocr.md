# DA10 NVIDIA Nemotron Parse vs RapidOCR (train)

358 train invoices with Nemotron output. 'sees' = the ground-truth value occurs in that reader's text
(RapidOCR column also counts the QR bill). 'apertus_right' = current pipeline (out/train/audit).
'wrong_nv_sees_ocr_not' = pipeline wrong, value visible to NVIDIA but not to RapidOCR/QR: the gain ceiling.

| field       |       n |   nvidia_sees |   rapidocr_sees |   apertus_right |   wrong_nv_sees_ocr_not |   wrong_total |
|:------------|--------:|--------------:|----------------:|----------------:|------------------------:|--------------:|
| IBAN        | 339.000 |         0.906 |           0.994 |           0.994 |                   1.000 |         2.000 |
| city        | 358.000 |         0.994 |           0.905 |           0.961 |                   8.000 |        14.000 |
| issuer UID  | 329.000 |         0.982 |           0.970 |           0.991 |                   2.000 |         3.000 |
| issuer name | 358.000 |         0.941 |           0.788 |           0.983 |                   3.000 |         6.000 |
| number      | 352.000 |         0.991 |           0.994 |           0.997 |                   0.000 |         1.000 |
| reference   | 237.000 |         0.903 |           0.987 |           0.987 |                   2.000 |         3.000 |
| street      | 358.000 |         1.000 |           0.922 |           0.969 |                   2.000 |        11.000 |
| subtotal    | 358.000 |         0.866 |           0.872 |           0.992 |                   0.000 |         3.000 |
| total       | 344.000 |         0.988 |           0.994 |           1.000 |                   0.000 |         0.000 |
| zip         | 358.000 |         1.000 |           1.000 |           0.997 |                   0.000 |         1.000 |
