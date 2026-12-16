"""Turn OCR'd receipt lines into structured data and flag what needs review.

The parser is deliberately rule-based: receipts follow a small set of layouts,
rules are easy to explain to a finance team, and every decision can be traced
to one line of the input. Anything the rules are unsure about becomes a flag
for a human instead of a silent guess.
"""
from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from datetime import date
from decimal import Decimal, InvalidOperation

MONEY = r"(?:₹|Rs\.?|INR|\$|€|£)?\s*-?\d{1,3}(?:,\d{3})*(?:\.\d{2})|(?:₹|Rs\.?|INR|\$|€|£)?\s*-?\d+\.\d{2}"
AMOUNT_AT_END = re.compile(rf"({MONEY})\s*$")
ALL_AMOUNTS = re.compile(MONEY)
GSTIN = re.compile(r"\b(\d{2}[A-Z]{5}\d{4}[A-Z][1-9A-Z]Z[0-9A-Z])\b")
QTY_X_PRICE = re.compile(r"(?P<qty>\d+(?:\.\d+)?)\s*(?:x|X|@|\*)\s*(?P<unit>(?:₹|Rs\.?|\$)?\s*\d+(?:\.\d{2})?)")
TRAILING_QTY_RATE = re.compile(r"\s(?P<qty>\d{1,3})\s+(?P<unit>\d+\.\d{2})\s*$")
TAX_RATE = re.compile(r"(\d{1,2}(?:\.\d{1,2})?)\s*%")

MONTHS = {m: i for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], start=1)}

KW_SUBTOTAL = ("SUBTOTAL", "SUB TOTAL", "SUB-TOTAL", "ITEM TOTAL", "TOTAL BEFORE TAX")
KW_TOTAL = ("GRAND TOTAL", "NET AMOUNT", "AMOUNT DUE", "BALANCE DUE", "NET PAYABLE", "TOTAL AMOUNT", "TOTAL")
KW_TAX = ("CGST", "SGST", "IGST", "UTGST", "GST", "VAT", "CESS", "SALES TAX", "TAX")
KW_DISCOUNT = ("DISCOUNT", "SAVINGS", "COUPON", "OFFER")
KW_ROUND = ("ROUND OFF", "ROUNDING", "ROUNDOFF", "ROUND-OFF")
KW_TIP = ("TIP", "SERVICE CHARGE")
KW_SKIP = ("CHANGE", "TENDERED", "CASH PAID", "CARD NO", "TXN", "APPROVAL", "THANK", "VISIT AGAIN",
           "ITEM QTY", "DESCRIPTION", "BILL NO", "INVOICE NO", "TABLE", "CASHIER", "PHONE", "TEL")
PAYMENT_WORDS = {"UPI": "UPI", "GPAY": "UPI", "PHONEPE": "UPI", "PAYTM": "UPI", "VISA": "card",
                 "MASTERCARD": "card", "RUPAY": "card", "CARD": "card", "CASH": "cash"}


def normalize_numeric(text: str) -> str:
    """Fix the OCR slips that break amounts: O/o for 0, l/I for 1, comma decimals."""
    def fix_token(tok: str) -> str:
        if any(c.isdigit() for c in tok):  # letters glued to digits: l2pc -> 12pc, 1O0 -> 100
            tok = re.sub(r"(?<=\d)[Oo]|[Oo](?=\d)", "0", tok)
            tok = re.sub(r"(?<=\d)[lI]|[lI](?=\d)", "1", tok)
        if sum(c.isdigit() for c in tok) >= max(2, len(tok) // 2):
            tok = tok.translate(str.maketrans({"O": "0", "o": "0", "l": "1", "I": "1"}))
            if re.fullmatch(r"-?\d+,\d{2}", tok):
                tok = tok.replace(",", ".")
        return tok
    return " ".join(fix_token(t) for t in text.split())


def to_decimal(raw: str) -> Decimal | None:
    cleaned = re.sub(r"[₹$€£,\s]|Rs\.?|INR", "", raw)
    try:
        return Decimal(cleaned)
    except InvalidOperation:
        return None


@dataclass
class LineItem:
    description: str
    amount: Decimal
    quantity: Decimal | None = None
    unit_price: Decimal | None = None
    confidence: float | None = None


@dataclass
class Flag:
    severity: str  # "error" needs a human, "warning" worth a look
    code: str
    message: str


@dataclass
class Receipt:
    merchant: str | None = None
    gstin: str | None = None
    date: str | None = None
    currency: str | None = None
    items: list[LineItem] = field(default_factory=list)
    subtotal: Decimal | None = None
    taxes: dict[str, Decimal] = field(default_factory=dict)
    discount: Decimal = Decimal("0")
    rounding: Decimal = Decimal("0")
    tip: Decimal = Decimal("0")
    total: Decimal | None = None
    payment_method: str | None = None
    ocr_variant: str | None = None
    flags: list[Flag] = field(default_factory=list)

    @property
    def status(self) -> str:
        return "review" if any(f.severity == "error" for f in self.flags) else "ok"

    @property
    def tax_total(self) -> Decimal:
        return sum(self.taxes.values(), Decimal("0"))

    def to_dict(self) -> dict:
        d = asdict(self)
        d["status"] = self.status
        d["tax_total"] = self.tax_total
        return _jsonable(d)


def _jsonable(obj):
    if isinstance(obj, Decimal):
        return str(obj)
    if isinstance(obj, dict):
        return {k: _jsonable(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_jsonable(v) for v in obj]
    return obj


def parse_date(text: str, dayfirst: bool = True) -> str | None:
    t = text.lower()
    m = re.search(r"\b(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})\b", t)
    if m:
        return _safe_date(int(m[1]), int(m[2]), int(m[3]))
    m = re.search(r"\b(\d{1,2})[-/.](\d{1,2})[-/.](\d{2,4})\b", t)
    if m:
        a, b, y = int(m[1]), int(m[2]), int(m[3])
        y = y + 2000 if y < 100 else y
        day, month = (a, b) if dayfirst else (b, a)
        if month > 12 and day <= 12:  # unambiguous the other way round
            day, month = month, day
        return _safe_date(y, month, day)
    m = re.search(r"\b(\d{1,2})[\s-]([a-z]{3})[a-z]*[\s,-]+(\d{2,4})\b", t)
    if m and m[2] in MONTHS:
        y = int(m[3])
        return _safe_date(y + 2000 if y < 100 else y, MONTHS[m[2]], int(m[1]))
    m = re.search(r"\b([a-z]{3})[a-z]*\s+(\d{1,2}),?\s+(\d{4})\b", t)
    if m and m[1] in MONTHS:
        return _safe_date(int(m[3]), MONTHS[m[1]], int(m[2]))
    return None


def _safe_date(y: int, m: int, d: int) -> str | None:
    try:
        return date(y, m, d).isoformat()
    except ValueError:
        return None


def _has_kw(upper: str, words) -> str | None:
    for w in words:
        if re.search(rf"(?<![A-Z]){re.escape(w)}(?![A-Z])", upper):
            return w
    return None


def _detect_currency(text: str) -> str | None:
    if re.search(r"₹|\bRs\.?|\bINR\b|GSTIN|CGST|SGST", text):
        return "INR"
    if "$" in text:
        return "USD"
    if "€" in text:
        return "EUR"
    if "£" in text:
        return "GBP"
    return None


def parse_receipt(lines: list[str] | list[tuple[str, float]], dayfirst: bool = True,
                  tolerance: Decimal = Decimal("0.05"), min_confidence: float = 60.0) -> Receipt:
    pairs = [(ln, None) if isinstance(ln, str) else (ln[0], ln[1]) for ln in lines]
    pairs = [(normalize_numeric(t.strip()), c) for t, c in pairs if t and t.strip()]
    r = Receipt()
    full = "\n".join(t for t, _ in pairs)
    r.currency = _detect_currency(full)
    g = GSTIN.search(full.upper())
    r.gstin = g[1] if g else None
    if r.gstin is None:
        labelled = re.search(r"GSTIN\W*([0-9A-Z]{10,18})", full.upper())
        if labelled:
            r.flags.append(Flag("warning", "GSTIN_UNREADABLE",
                                f"A GSTIN is printed but reads as '{labelled[1]}', which is not a valid shape."))

    in_footer = False
    for text, conf in pairs:
        upper = text.upper()
        if r.date is None:
            r.date = parse_date(text, dayfirst=dayfirst)
        if r.payment_method is None:
            for word, method in PAYMENT_WORDS.items():
                if re.search(rf"\b{word}\b", upper):
                    r.payment_method = method
                    break
        amt_m = AMOUNT_AT_END.search(text)
        if r.merchant is None and not amt_m and sum(c.isalpha() for c in text) >= 3 \
                and not GSTIN.search(upper) and not parse_date(text) \
                and not _has_kw(upper, ("TAX INVOICE", "RECEIPT", "INVOICE", "BILL")):
            r.merchant = text.title() if text.isupper() else text
            continue
        if not amt_m:
            continue
        amount = to_decimal(amt_m[1])
        if amount is None:
            continue
        label = text[: amt_m.start()].strip()
        low_conf = conf is not None and conf < min_confidence

        if _has_kw(upper, KW_SUBTOTAL):
            r.subtotal, in_footer = amount, True
        elif _has_kw(upper, KW_ROUND):
            r.rounding += amount
        elif _has_kw(upper, KW_DISCOUNT):
            r.discount += abs(amount)
            in_footer = True
        elif _has_kw(upper, KW_TIP):
            r.tip += amount
        elif re.search(r"TOTAL (?:TAX|GST)|TAX TOTAL|GST TOTAL", upper):
            if not r.taxes:  # a summary line only counts when no breakdown was printed
                r.taxes["TAX"] = amount
            in_footer = True
        elif _has_kw(upper, KW_TOTAL):
            if r.total is None or _has_kw(upper, ("GRAND TOTAL", "NET PAYABLE", "AMOUNT DUE", "NET AMOUNT")):
                r.total = amount
            in_footer = True
        elif kw := _has_kw(upper, KW_TAX):
            rate = TAX_RATE.search(text)
            name = kw + (f" {rate[1]}%" if rate else "")
            while name in r.taxes:
                name += "'"
            r.taxes[name] = amount
            in_footer = True
        elif _has_kw(upper, KW_SKIP) or in_footer:
            continue
        elif sum(c.isalpha() for c in label) >= 2:
            r.items.append(_make_item(label, amount, conf))
        if low_conf:
            r.flags.append(Flag("warning", "LOW_CONFIDENCE",
                                f"OCR confidence {conf:.0f} on a line with an amount: '{text}'"))
    _check(r, tolerance)
    return r


def _make_item(label: str, amount: Decimal, conf: float | None) -> LineItem:
    qty = unit = None
    m = QTY_X_PRICE.search(label)
    if m:
        qty, unit = to_decimal(m["qty"]), to_decimal(m["unit"])
        label = (label[: m.start()] + label[m.end():]).strip()
    else:
        m = TRAILING_QTY_RATE.search(" " + label)
        if m:
            qty, unit = to_decimal(m["qty"]), to_decimal(m["unit"])
            label = (" " + label)[: m.start()].strip()
    return LineItem(description=label, amount=amount, quantity=qty, unit_price=unit, confidence=conf)


def _check(r: Receipt, tol: Decimal) -> None:
    add = r.flags.append
    if r.total is None:
        add(Flag("error", "MISSING_TOTAL", "No total line found."))
    if r.date is None:
        add(Flag("warning", "MISSING_DATE", "No readable date found."))
    if not r.items:
        add(Flag("warning", "NO_ITEMS", "No line items found."))
    items_sum = sum((i.amount for i in r.items), Decimal("0"))
    amounts_confirmed = r.subtotal is not None and abs(items_sum - r.subtotal) <= tol
    for it in r.items:
        if it.quantity is not None and it.unit_price is not None:
            expected = (it.quantity * it.unit_price).quantize(Decimal("0.01"))
            if abs(expected - it.amount) > tol:
                implied = it.amount / it.quantity if it.quantity else None
                if amounts_confirmed and implied is not None and implied == implied.quantize(Decimal("0.01")) \
                        and _one_char_apart(f"{implied:.2f}", f"{it.unit_price:.2f}"):
                    # One misread digit in the unit price; the line amount is confirmed by the
                    # subtotal check below, so trust it and say so.
                    add(Flag("warning", "UNIT_PRICE_CORRECTED",
                             f"'{it.description}': unit price read as {it.unit_price}, corrected to {implied:.2f}"
                             f" from {it.quantity} x = {it.amount}"))
                    it.unit_price = implied.quantize(Decimal("0.01"))
                else:
                    add(Flag("error", "ITEM_MATH",
                             f"'{it.description}': {it.quantity} x {it.unit_price} = {expected},"
                             f" receipt says {it.amount}"))
    if r.items and r.subtotal is not None and abs(items_sum - r.subtotal) > tol:
        add(Flag("error", "SUBTOTAL_MISMATCH",
                 f"Items add up to {items_sum}, subtotal says {r.subtotal} (a line may be misread or missing)."))
    base = r.subtotal if r.subtotal is not None else (items_sum if r.items else None)
    if base is not None and r.total is not None:
        expected = base - r.discount + r.tax_total + r.rounding + r.tip
        if abs(expected - r.total) > tol:
            add(Flag("error", "TOTAL_MISMATCH",
                     f"Subtotal {base} - discount {r.discount} + tax {r.tax_total} + rounding {r.rounding}"
                     f" + tip {r.tip} = {expected}, total says {r.total}."))
    if r.total is not None and r.total < 0:
        add(Flag("warning", "NEGATIVE_TOTAL", "Total is negative: likely a refund receipt."))


def _one_char_apart(a: str, b: str) -> bool:
    return len(a) == len(b) and sum(x != y for x, y in zip(a, b)) == 1
