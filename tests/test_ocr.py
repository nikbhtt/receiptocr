import shutil

import pytest
from PIL import Image, ImageDraw

from receiptocr import scan
from receiptocr.ocr import _otsu, estimate_skew, parse_tsv
from receiptocr.synth import render, sample_specs

HAS_TESSERACT = shutil.which("tesseract") is not None

TSV = "\t".join(["level", "page_num", "block_num", "par_num", "line_num", "word_num",
                 "left", "top", "width", "height", "conf", "text"]) + "\n" + "\n".join([
    "5\t1\t1\t1\t2\t1\t10\t60\t50\t20\t90\tSubtotal",
    "5\t1\t1\t1\t2\t2\t300\t60\t50\t20\t70\t854.00",
    "5\t1\t1\t1\t1\t1\t10\t10\t50\t20\t96\tFRESH",
    "5\t1\t1\t1\t1\t2\t80\t10\t50\t20\t94\tBASKET",
    "4\t1\t1\t1\t1\t0\t10\t10\t200\t20\t-1\t",
    "5\t1\t1\t1\t3\t1\t10\t90\t50\t20\t-1\t ",
])


def test_tsv_words_are_grouped_into_ordered_lines_with_mean_confidence():
    lines = parse_tsv(TSV)
    assert [ln.text for ln in lines] == ["FRESH BASKET", "Subtotal 854.00"]
    assert lines[0].confidence == 95.0 and lines[1].confidence == 80.0


def test_otsu_threshold_splits_ink_from_paper():
    img = Image.new("L", (100, 100), 230)
    ImageDraw.Draw(img).rectangle((0, 0, 40, 100), fill=30)
    assert 30 <= _otsu(img) < 230


def test_skew_estimate_recovers_a_tilted_receipt():
    img = render(sample_specs()[0]).rotate(3, expand=True, fillcolor=250)
    assert abs(estimate_skew(img) + 3) <= 1.0
    assert abs(estimate_skew(render(sample_specs()[0]))) <= 0.5


def test_synthetic_amounts_follow_indian_bill_rounding():
    a = sample_specs()[0].amounts()
    assert str(a["subtotal"]) == "854.00" and str(a["half_gst"]) == "21.35"
    assert str(a["total"]) == "897" and str(a["rounding"]) == "0.30"


@pytest.mark.skipif(not HAS_TESSERACT, reason="tesseract not installed")
@pytest.mark.parametrize("noise,rotate", [(0.0, 0.0), (0.02, 0.0), (0.01, 3.0)])
def test_end_to_end_ocr_on_synthetic_receipts(tmp_path, noise, rotate):
    results = []
    for i, spec in enumerate(sample_specs()):
        p = tmp_path / f"r{i}.png"
        render(spec, noise=noise, rotate=rotate, seed=i).save(p)
        results.append(scan(p))
    good, cafe, tampered = results
    assert good.status == "ok" and str(good.total) == "897.00" and len(good.items) == 4
    assert good.date == "2026-12-14"
    # heavy speckle can garble the GSTIN; it must then be flagged, never silently dropped
    assert good.gstin == "27ABCDE1234F1Z0" or "GSTIN_UNREADABLE" in [f.code for f in good.flags]
    assert cafe.status == "ok" and str(cafe.total) == "457.00" and cafe.payment_method == "card"
    assert tampered.status == "review"
    assert "TOTAL_MISMATCH" in [f.code for f in tampered.flags]
