# receiptocr

Turn photos and scans of shop receipts into structured data you can load into
a spreadsheet or an expense system. Then check that data against the
receipt's own arithmetic, so a misread digit gets flagged instead of slipping
into the books.

```
$ receiptocr synth samples/            # three synthetic receipts to try it on
$ receiptocr scan samples/ --format md

3 receipts: 2 ok, 1 need review.

| File          | Status | Merchant             | Date       | Items | Tax   | Total  | Flags          |
|---------------|--------|----------------------|------------|-------|-------|--------|----------------|
| receipt_1.png | ok     | Fresh Basket Grocers | 2026-12-14 | 4     | 42.70 | 897.00 | -              |
| receipt_2.png | ok     | Chai Point Cafe      | 2026-12-15 | 3     | 21.76 | 457.00 | -              |
| receipt_3.png | review | City Pharmacy        | 2026-12-16 | 3     | 29.40 | 999.00 | TOTAL_MISMATCH |

- error TOTAL_MISMATCH: Subtotal 245.00 - discount 0 + tax 29.40 + rounding -0.40 + tip 0 = 274.00, total says 999.00.
```

## The problem

Expense claims, small-business bookkeeping and reimbursement teams all start
from the same input: a pile of receipt images. Typing them in is slow.
Plain OCR is fast but wrong in quiet ways. A `0` read as `9` in one amount
still looks like a perfectly plausible number, and nobody notices until the
month doesn't reconcile.

## What it does

1. **Cleans the image.** Converts to grayscale, removes speckle, upscales
   small photos, stretches contrast and straightens tilted receipts (up to
   about ±6°, using a projection-profile estimate). Then it runs
   [Tesseract](https://github.com/tesseract-ocr/tesseract) and keeps a
   confidence score for every line.
2. **Parses the text.** Pulls out the merchant, GSTIN, date (day-first or
   month-first, numeric or written months), line items with quantity and
   unit price, subtotal, each tax line (CGST/SGST/IGST/VAT/sales tax,
   including the rate), discount, round-off, tip, total, currency and
   payment method.
3. **Checks the maths.** Runs the same checks a finance team would:
   - quantity × unit price = line amount;
   - the items add up to the subtotal;
   - subtotal − discount + tax + round-off + tip = total.
4. **Re-reads before giving up.** If the numbers don't reconcile, it runs
   OCR again with a different cleanup (a black-and-white threshold, then no
   cleanup) and keeps the reading with the fewest errors. `ocr_variant` says
   which reading was used.
5. **Flags instead of guessing.** Each receipt comes back `ok` or `review`,
   with reasons:

| Code | Severity | Meaning |
|---|---|---|
| `TOTAL_MISMATCH` | error | The components don't add up to the printed total |
| `SUBTOTAL_MISMATCH` | error | Items don't add up to the subtotal (a line was misread or missed) |
| `ITEM_MATH` | error | qty × unit price ≠ line amount |
| `MISSING_TOTAL` | error | No total line found |
| `UNIT_PRICE_CORRECTED` | warning | One digit of a unit price was misread; it was repaired because the subtotal confirms the line amount |
| `LOW_CONFIDENCE` | warning | Tesseract was unsure about a line that carries an amount |
| `GSTIN_UNREADABLE` | warning | A GSTIN is printed but didn't come out in a valid shape |
| `MISSING_DATE`, `NO_ITEMS`, `NEGATIVE_TOTAL` | warning | Worth a look |

The output is JSON, CSV (one summary row per receipt plus a separate items
file) or a Markdown report. With `--strict`, the command exits with code 1
when any receipt needs review, so you can use it as a gate in a pipeline.

## Quick start

```bash
# 1. Tesseract itself
sudo apt-get install tesseract-ocr        # Ubuntu / Debian
brew install tesseract                    # macOS
# Windows: the UB Mannheim installer, then add it to PATH

# 2. This package (Pillow is the only Python dependency)
pip install -e ".[dev]"

receiptocr synth samples/                                 # sample images
receiptocr scan samples/ --format csv --out claims.csv    # writes claims.csv + claims_items.csv
receiptocr scan samples/ --format json --strict           # exit 1 if anything needs review
receiptocr parse-text examples/receipt_text.txt           # parse text you already OCR'd elsewhere
```

Use the library directly:

```python
from receiptocr import scan, parse_receipt

r = scan("lunch.jpg")
print(r.status, r.total, [f.code for f in r.flags])

r = parse_receipt(open("ocr_output.txt").read().splitlines(), dayfirst=False)
```

## Design choices

- **The receipt is its own test oracle.** You can't tell whether OCR is
  right just by looking at its output. But a receipt carries redundant
  information: line amounts, a subtotal, tax and a total that must agree.
  Every check here uses that redundancy, which is why a misprinted or
  tampered total (sample 3) is caught even though every character was read
  correctly.
- **Rules, not a black box, for parsing.** Receipt layouts are few and
  regular. Rules are easy to explain to an auditor, and each value can be
  traced back to one line of text. Ambiguity becomes a flag, never a silent
  guess.
- **Repair only when it's proven.** A unit price is corrected only if
  exactly one character differs and the subtotal independently confirms the
  line amount. Otherwise the receipt goes to a human.
- **Money uses `Decimal`**, never floats.
- **Tesseract is called through its CLI** (TSV output). That avoids a
  wrapper dependency and gives word-level confidence. Pillow is the only
  Python requirement.
- **Synthetic receipts for testing.** `receiptocr.synth` renders receipts
  with known values, optional speckle noise, blur and rotation. The
  end-to-end tests run real OCR on them without needing anyone's private
  receipts.

## Tests

```
pytest -q        # 33 tests
```

- **Parser tests** use plain text, so they run without Tesseract: Indian
  GST, US sales tax with tip, discounts, round-off, date formats, OCR digit
  slips, and every flag.
- **OCR tests** cover TSV grouping, the Otsu threshold and skew estimation.
- **End-to-end runs** cover clean, heavily speckled and 3°-tilted receipts.
  They are skipped automatically if Tesseract isn't installed.
- **CI** installs Tesseract and runs the whole suite on Python 3.10 and 3.12.

## Limits (measured on the synthetic set)

- Clean, speckled (2% noise) and tilted (up to 4°) receipts all reconcile.
- Strong blur combined with tilt still produces misreads. These come back
  as `review` with the reason, not as wrong data marked `ok`.
- Thermal-paper fade, crumpled receipts and handwritten amounts are not
  handled.
- Layout parsing targets single-column retail receipts. Multi-column
  invoices are a different problem.

## License

MIT
