"""Thin wrapper around the Tesseract CLI.

We call the `tesseract` binary directly and read its TSV output, so the only
Python dependency is Pillow (for preprocessing). TSV gives a confidence score
per word, which we roll up into per-line confidence.
"""
from __future__ import annotations

import csv
import io
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageFilter, ImageOps


class TesseractNotFound(RuntimeError):
    pass


@dataclass
class OcrLine:
    text: str
    confidence: float  # 0-100, mean of word confidences
    top: int


def tesseract_path() -> str:
    exe = shutil.which("tesseract")
    if not exe:
        raise TesseractNotFound(
            "tesseract is not installed. On Ubuntu: sudo apt-get install tesseract-ocr; "
            "on macOS: brew install tesseract; on Windows: install the UB Mannheim build."
        )
    return exe


def preprocess(img: Image.Image, target_width: int = 1400, binarize: bool = False) -> Image.Image:
    """Grayscale, denoise, upscale small images, boost contrast, straighten and binarise.

    Phone photos of receipts are often small, low-contrast and slightly noisy.
    These steps are cheap and help Tesseract more than anything fancier.
    """
    g = ImageOps.grayscale(img).filter(ImageFilter.MedianFilter(3))  # remove speckle before scaling it up
    if g.width < target_width:
        scale = target_width / g.width
        g = g.resize((target_width, int(g.height * scale)), Image.LANCZOS)
    g = ImageOps.autocontrast(g, cutoff=1)
    angle = estimate_skew(g)
    if angle:
        g = g.rotate(angle, resample=Image.BICUBIC, expand=True, fillcolor=255)
    if not binarize:
        return g
    threshold = _otsu(g)
    return g.point(lambda p: 255 if p > threshold else 0)


def estimate_skew(img: Image.Image, max_angle: float = 6.0, step: float = 0.5) -> float:
    """Find the rotation that makes text rows sharpest (projection-profile method).

    Rotating by the right angle lines the text up with pixel rows, so the row
    sums alternate strongly between ink and paper; we pick the angle with the
    highest variance of row sums. Runs on a small copy, so it costs milliseconds.
    """
    small = img.copy()
    small.thumbnail((500, 500))
    t = _otsu(small)
    ink = small.point(lambda p: 255 if p <= t else 0)
    best_angle, best_score = 0.0, -1.0
    a = -max_angle
    while a <= max_angle + 1e-9:
        rot = ink.rotate(a, resample=Image.NEAREST, expand=False, fillcolor=0)
        w, h = rot.size
        data = rot.tobytes()
        rows = [sum(data[y * w:(y + 1) * w]) for y in range(h)]
        mean = sum(rows) / h
        score = sum((r - mean) ** 2 for r in rows)
        if score > best_score:
            best_angle, best_score = a, score
        a += step
    return best_angle


def _otsu(img: Image.Image) -> int:
    hist = img.histogram()[:256]
    total = sum(hist)
    sum_all = sum(i * h for i, h in enumerate(hist))
    sum_b = w_b = 0.0
    best, best_t = -1.0, 127
    for t in range(256):
        w_b += hist[t]
        if w_b == 0:
            continue
        w_f = total - w_b
        if w_f == 0:
            break
        sum_b += t * hist[t]
        m_b = sum_b / w_b
        m_f = (sum_all - sum_b) / w_f
        between = w_b * w_f * (m_b - m_f) ** 2
        if between > best:
            best, best_t = between, t
    return best_t


def parse_tsv(tsv: str) -> list[OcrLine]:
    """Group Tesseract TSV words into lines with a mean confidence."""
    groups: dict[tuple, list[tuple[str, float, int, int]]] = {}
    reader = csv.DictReader(io.StringIO(tsv), delimiter="\t", quoting=csv.QUOTE_NONE)
    for row in reader:
        if row.get("level") != "5":
            continue
        text = (row.get("text") or "").strip()
        if not text:
            continue
        try:
            conf = float(row["conf"])
        except (TypeError, ValueError):
            continue
        if conf < 0:
            continue
        key = (row["page_num"], row["block_num"], row["par_num"], row["line_num"])
        groups.setdefault(key, []).append((text, conf, int(row["left"]), int(row["top"])))
    lines = []
    for words in groups.values():
        words.sort(key=lambda w: w[2])
        text = " ".join(w[0] for w in words)
        conf = sum(w[1] for w in words) / len(words)
        lines.append(OcrLine(text=text, confidence=round(conf, 1), top=min(w[3] for w in words)))
    lines.sort(key=lambda line: line.top)
    return lines


VARIANTS = ("gray", "binary", "raw")


def ocr_image(path: str | Path, lang: str = "eng", do_preprocess: bool = True,
              variant: str = "gray") -> list[OcrLine]:
    """OCR one image. `variant`: gray (default cleanup), binary (cleanup plus a
    black/white threshold) or raw (no cleanup)."""
    exe = tesseract_path()
    img = Image.open(path)
    if do_preprocess and variant != "raw":
        img = preprocess(img, binarize=(variant == "binary"))
    with tempfile.TemporaryDirectory() as tmp:
        src = Path(tmp) / "in.png"
        img.save(src)
        proc = subprocess.run(
            [exe, str(src), "stdout", "-l", lang, "--psm", "6", "tsv"],
            capture_output=True, text=True, check=False,
        )
    if proc.returncode != 0:
        raise RuntimeError(f"tesseract failed: {proc.stderr.strip()[:300]}")
    return parse_tsv(proc.stdout)
