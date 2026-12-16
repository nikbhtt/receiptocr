import json
from decimal import Decimal as D

import pytest

from receiptocr.parse import normalize_numeric, parse_date, parse_receipt

GROCERY = """FRESH BASKET GROCERS
GSTIN 27ABCDE1234F1Z0
TAX INVOICE
Date: 14/12/2026  Bill No: 1042
----------------------------------------
Milk 1L 2 x 54.00                 108.00
Bread                              45.00
Eggs 12pc                          89.00
Basmati Rice 5kg                  612.00
----------------------------------------
Subtotal                          854.00
CGST 2.5%                          21.35
SGST 2.5%                          21.35
Round off                           0.30
TOTAL                         Rs. 897.00
Paid by UPI
Thank you, visit again""".splitlines()


def codes(r):
    return [f.code for f in r.flags]


def test_clean_receipt_parses_every_field():
    r = parse_receipt(GROCERY)
    assert r.merchant == "Fresh Basket Grocers"
    assert r.gstin == "27ABCDE1234F1Z0"
    assert r.date == "2026-12-14"
    assert r.currency == "INR"
    assert [i.description for i in r.items] == ["Milk 1L", "Bread", "Eggs 12pc", "Basmati Rice 5kg"]
    assert (r.items[0].quantity, r.items[0].unit_price) == (D("2"), D("54.00"))
    assert r.subtotal == D("854.00") and r.tax_total == D("42.70")
    assert r.rounding == D("0.30") and r.total == D("897.00")
    assert r.payment_method == "UPI"
    assert r.status == "ok" and r.flags == []


def test_wrong_total_needs_review():
    lines = [ln.replace("Rs. 897.00", "Rs. 987.00") for ln in GROCERY]
    r = parse_receipt(lines)
    assert r.status == "review" and "TOTAL_MISMATCH" in codes(r)


def test_missing_item_line_is_caught_by_subtotal():
    lines = [ln for ln in GROCERY if not ln.startswith("Bread")]
    r = parse_receipt(lines)
    assert "SUBTOTAL_MISMATCH" in codes(r)


def test_item_quantity_maths_is_checked():
    lines = [ln.replace("108.00", "110.00") if ln.startswith("Milk") else ln for ln in GROCERY]
    r = parse_receipt(lines)
    assert "ITEM_MATH" in codes(r)


def test_missing_total_is_an_error_not_a_guess():
    r = parse_receipt([ln for ln in GROCERY if "TOTAL" not in ln.upper() or "SUB" in ln.upper()])
    assert r.total is None and "MISSING_TOTAL" in codes(r) and r.status == "review"


def test_discount_and_tax_summary_line_not_double_counted():
    lines = ["Corner Store", "01-12-2026", "Soap 3 x 40.00  120.00", "Shampoo  230.00",
             "Subtotal 350.00", "Discount -50.00", "CGST 9% 27.00", "SGST 9% 27.00",
             "Total Tax 54.00", "Grand Total 354.00", "Paid by card"]
    r = parse_receipt(lines)
    assert r.discount == D("50.00")
    assert r.tax_total == D("54.00")
    assert r.total == D("354.00") and r.status == "ok"
    assert r.payment_method == "card"


def test_us_receipt_with_sales_tax_and_tip():
    lines = ["Blue Door Diner", "Dec 16, 2026", "Pancakes  $12.50", "Coffee 2 x 3.25  $6.50",
             "Subtotal $19.00", "Sales Tax 8.875% $1.69", "Tip $3.00", "Total $23.69", "VISA ****1234"]
    r = parse_receipt(lines, dayfirst=False)
    assert r.currency == "USD" and r.date == "2026-12-16"
    assert r.tip == D("3.00") and r.status == "ok"
    assert r.payment_method == "card"


def test_low_ocr_confidence_on_amount_lines_is_flagged():
    lines = [(t, 95.0) for t in GROCERY]
    lines[6] = (lines[6][0], 41.0)  # the milk line
    r = parse_receipt(lines)
    assert "LOW_CONFIDENCE" in codes(r)
    assert r.status == "ok"  # a warning, the maths still reconciles


@pytest.mark.parametrize("raw,expected", [
    ("1O8,00", "108.00"), ("Eggs l2pc", "Eggs 12pc"), ("Total 4I5.00", "Total 415.00"),
    ("Oil Bread Olive", "Oil Bread Olive"),
])
def test_normalize_fixes_ocr_digit_slips_only(raw, expected):
    assert normalize_numeric(raw) == expected


@pytest.mark.parametrize("text,dayfirst,expected", [
    ("Date: 14/12/2026", True, "2026-12-14"),
    ("2026-12-15 18:42", True, "2026-12-15"),
    ("16 Dec 2026", True, "2026-12-16"),
    ("December 16, 2026", True, "2026-12-16"),
    ("03/04/26", True, "2026-04-03"),
    ("03/04/26", False, "2026-03-04"),
    ("12/25/2026", True, "2026-12-25"),  # unambiguous, so day-first does not break it
    ("31/02/2026", True, None),
])
def test_dates(text, dayfirst, expected):
    assert parse_date(text, dayfirst=dayfirst) == expected


def test_to_dict_is_json_ready():
    d = parse_receipt(GROCERY).to_dict()
    back = json.loads(json.dumps(d))
    assert back["total"] == "897.00" and back["status"] == "ok" and len(back["items"]) == 4


def test_single_misread_digit_in_unit_price_is_repaired_with_a_warning():
    lines = [ln.replace("2 x 54.00", "2 x 54.08") for ln in GROCERY]
    r = parse_receipt(lines)
    assert r.items[0].unit_price == D("54.00")
    assert "UNIT_PRICE_CORRECTED" in codes(r) and r.status == "ok"


def test_garbled_gstin_is_flagged_not_dropped():
    lines = [ln.replace("27ABCDE1234F1Z0", "27ABCDE1234F12Z0") for ln in GROCERY]
    r = parse_receipt(lines)
    assert r.gstin is None and "GSTIN_UNREADABLE" in codes(r)
