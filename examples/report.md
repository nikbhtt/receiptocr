# Receipt scan report

3 receipts: 2 ok, 1 need review.

| File | Status | Merchant | Date | Items | Tax | Total | Flags |
|---|---|---|---|---|---|---|---|
| receipt_1.png | ok | Fresh Basket Grocers | 2026-12-14 | 4 | 42.70 | 897.00 | - |
| receipt_2.png | ok | Chai Point Cafe | 2026-12-15 | 3 | 21.76 | 457.00 | - |
| receipt_3.png | review | City Pharmacy | 2026-12-16 | 3 | 29.40 | 999.00 | TOTAL_MISMATCH |

## receipt_3.png

- **error** TOTAL_MISMATCH: Subtotal 245.00 - discount 0 + tax 29.40 + rounding -0.40 + tip 0 = 274.00, total says 999.00.
