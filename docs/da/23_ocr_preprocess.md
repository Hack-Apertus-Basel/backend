# DA23 Preprocessing scans and photos before OCR (train, issue #23)

358 train invoices without a text layer (713 pages). A field counts as read when its
ground-truth value occurs in the RapidOCR text (case, spaces and punctuation ignored; amounts as 1234.56).
raw = 200 DPI render as before; pre = preprocess().

## Real scans and photos: share of ground-truth fields found in the OCR text

| field       |   raw |   pre |        n |
|:------------|------:|------:|---------:|
| IBAN        | 0.994 | 0.991 |  339.000 |
| city        | 0.911 | 0.911 |  358.000 |
| issuer UID  | 0.970 | 0.967 |  331.000 |
| issuer name | 0.785 | 0.785 |  358.000 |
| number      | 0.994 | 0.994 |  350.000 |
| reference   | 0.991 | 0.991 |  235.000 |
| street      | 0.908 | 0.911 |  358.000 |
| subtotal    | 0.866 | 0.866 |  358.000 |
| total       | 0.994 | 0.991 |  345.000 |
| zip         | 1.000 | 1.000 |  358.000 |
| ALL fields  | 0.939 | 0.938 | 3390.000 |

QR bill decoded: raw 209/358, pre 209/358, raw or pre 209/358.

Steps applied to the real pages: warped 318, CLAHE 0, turned 0, deskewed 81 (median |skew| of those 1.15 deg).

## Stress set: page 1 of 60 invoices turned or tilted

fields: share of ground-truth fields found in the OCR text (only fields printed on page 1 can be found);
order: share of the OCR text in the upright page's reading order; qr: QR bill decode rate on page 1.

| kind   |   fields raw |   fields pre |   order raw |   order pre |   qr raw |   qr pre |   n invoices |
|:-------|-------------:|-------------:|------------:|------------:|---------:|---------:|-------------:|
| rot180 |        0.682 |        0.703 |       0.262 |       0.959 |    0.033 |    0.033 |       60.000 |
| rot90  |        0.703 |        0.705 |       0.306 |       0.961 |    0.033 |    0.033 |       60.000 |
| skew+5 |        0.700 |        0.700 |       0.765 |       0.951 |    0.033 |    0.033 |       60.000 |
| skew-5 |        0.693 |        0.696 |       0.709 |       0.946 |    0.033 |    0.033 |       60.000 |
## History of the settings (same 358 invoices)

| version | change | fields raw | fields pre |
|---------|--------|-----------:|-----------:|
| 1 | CLAHE on every page, deskew from 0.3 deg, warp at photo size, 180 turn on 3+ lines | 0.939 | 0.937 (without CLAHE 0.936) |
| 2 | warp keeps the frame's resolution, deskew from 1 deg, 180 turn needs 8+ lines and a 3:1 vote, CLAHE only on "low-contrast" pages | 0.939 | 0.938 |
| 3 | CLAHE off by default (`use_clahe=True` turns it on) | 0.9386 | 0.9381 |

Version 1 turned two sparse pages (a footer and three lines) upside down by mistake; version 2 fixed that.
The remaining differences in version 3 are 8 fields lost and 6 gained, all on warped photos with no
common pattern (corner angles, tilt and page size look the same for gains and losses): resampling noise.
