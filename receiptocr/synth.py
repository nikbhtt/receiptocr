"""Render synthetic receipts as images, so the OCR pipeline can be tested end to end
without any real (and private) customer receipts."""
from __future__ import annotations

import random
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

FONT_CANDIDATES = [
    "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf",
    "/usr/share/fonts/dejavu/DejaVuSansMono.ttf",
    "/Library/Fonts/Courier New.ttf",
    "/System/Library/Fonts/Menlo.ttc",
    "C:/Windows/Fonts/consola.ttf",
]
WIDTH_CHARS = 40
CENT = Decimal("0.01")


def money(x: Decimal) -> str:
    return f"{x.quantize(CENT, ROUND_HALF_UP):,.2f}"


@dataclass
class ReceiptSpec:
    merchant: str
    items: list[tuple[str, int, Decimal]]  # description, qty, unit price
    date: str = "14/12/2026"
    gstin: str | None = None
    gst_rate: Decimal | None = Decimal("5")  # split into CGST + SGST
    discount: Decimal = Decimal("0")
    payment: str = "UPI"
    currency_symbol: str = "Rs."
    total_override: Decimal | None = None  # to simulate a misprinted / tampered total
    footer: list[str] = field(default_factory=lambda: ["Thank you, visit again"])

    def amounts(self) -> dict:
        lines = [(d, q, u, (u * q).quantize(CENT)) for d, q, u in self.items]
        subtotal = sum((a for *_, a in lines), Decimal("0"))
        taxable = subtotal - self.discount
        half = (taxable * (self.gst_rate or 0) / 200).quantize(CENT, ROUND_HALF_UP)
        exact = taxable + 2 * half
        total = exact.quantize(Decimal("1"), ROUND_HALF_UP)  # Indian retail rounds the bill
        rounding = total - exact
        if self.total_override is not None:
            total = self.total_override
        return {"lines": lines, "subtotal": subtotal, "half_gst": half, "rounding": rounding, "total": total}


def text_lines(spec: ReceiptSpec) -> list[str]:
    a = spec.amounts()

    def row(left: str, right: str) -> str:
        return left[: WIDTH_CHARS - len(right) - 1].ljust(WIDTH_CHARS - len(right)) + right

    out = [spec.merchant.upper().center(WIDTH_CHARS).rstrip()]
    if spec.gstin:
        out.append(f"GSTIN {spec.gstin}")
    out += ["TAX INVOICE", f"Date: {spec.date}  Bill No: 1042", "-" * WIDTH_CHARS]
    for desc, qty, unit, amt in a["lines"]:
        if qty > 1:
            out.append(row(f"{desc} {qty} x {money(unit)}", money(amt)))
        else:
            out.append(row(desc, money(amt)))
    out.append("-" * WIDTH_CHARS)
    out.append(row("Subtotal", money(a["subtotal"])))
    if spec.discount:
        out.append(row("Discount", "-" + money(spec.discount)))
    if spec.gst_rate:
        half_rate = spec.gst_rate / 2
        out.append(row(f"CGST {half_rate:g}%", money(a["half_gst"])))
        out.append(row(f"SGST {half_rate:g}%", money(a["half_gst"])))
    if a["rounding"]:
        out.append(row("Round off", money(a["rounding"])))
    out.append(row("TOTAL", f"{spec.currency_symbol} {money(a['total'])}"))
    out.append(f"Paid by {spec.payment}")
    out += spec.footer
    return out


def load_font(size: int) -> ImageFont.ImageFont:
    for path in FONT_CANDIDATES:
        if Path(path).exists():
            return ImageFont.truetype(path, size)
    return ImageFont.load_default()


def render(spec: ReceiptSpec, noise: float = 0.0, rotate: float = 0.0, blur: float = 0.0,
           seed: int = 0, font_size: int = 26) -> Image.Image:
    font = load_font(font_size)
    lines = text_lines(spec)
    line_h = int(font_size * 1.45)
    w = int(font_size * 0.62 * WIDTH_CHARS) + 80
    h = line_h * len(lines) + 80
    img = Image.new("L", (w, h), 250)
    d = ImageDraw.Draw(img)
    for i, line in enumerate(lines):
        d.text((40, 40 + i * line_h), line, fill=20, font=font)
    if noise:
        rng = random.Random(seed)
        px = img.load()
        for _ in range(int(w * h * noise)):
            x, y = rng.randrange(w), rng.randrange(h)
            px[x, y] = rng.choice((0, 255, 180))
    if blur:
        img = img.filter(ImageFilter.GaussianBlur(blur))
    if rotate:
        img = img.rotate(rotate, expand=True, fillcolor=250)
    return img


def sample_specs() -> list[ReceiptSpec]:
    D = Decimal
    return [
        ReceiptSpec("Fresh Basket Grocers", [("Milk 1L", 2, D("54.00")), ("Bread", 1, D("45.00")),
                    ("Eggs 12pc", 1, D("89.00")), ("Basmati Rice 5kg", 1, D("612.00"))],
                    gstin="27ABCDE1234F1Z0"),
        ReceiptSpec("Chai Point Cafe", [("Masala Chai", 3, D("40.00")), ("Veg Sandwich", 2, D("110.00")),
                    ("Brownie", 1, D("95.00"))], date="2026-12-15", gst_rate=D("5"), payment="card"),
        ReceiptSpec("City Pharmacy", [("Paracetamol 500mg", 2, D("32.50")), ("Bandage Roll", 1, D("60.00")),
                    ("Hand Sanitiser", 1, D("120.00"))], date="16 Dec 2026", gst_rate=D("12"),
                    payment="cash", total_override=D("999.00")),
    ]
