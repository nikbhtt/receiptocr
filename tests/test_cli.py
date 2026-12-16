from pathlib import Path

from receiptocr.cli import main

TEXT = "Corner Store\n01-12-2026\nSoap 3 x 40.00  120.00\nSubtotal 120.00\nCGST 9% 10.80\nSGST 9% 10.80\nTotal 141.60\n"


def test_parse_text_csv_writes_summary_and_items(tmp_path):
    f = tmp_path / "r.txt"
    f.write_text(TEXT)
    out = tmp_path / "out.csv"
    assert main(["parse-text", str(f), "--format", "csv", "--out", str(out)]) == 0
    assert "Corner Store" in out.read_text()
    items = (tmp_path / "out_items.csv").read_text()
    assert "Soap" in items and "120.00" in items


def test_strict_exit_code_when_a_receipt_needs_review(tmp_path, capsys):
    f = tmp_path / "bad.txt"
    f.write_text(TEXT.replace("Total 141.60", "Total 150.00"))
    assert main(["parse-text", str(f), "--format", "md", "--strict"]) == 1
    assert "TOTAL_MISMATCH" in capsys.readouterr().out


def test_synth_writes_sample_images(tmp_path):
    assert main(["synth", str(tmp_path / "imgs")]) == 0
    assert sorted(p.name for p in Path(tmp_path / "imgs").glob("*.png")) == [
        "receipt_1.png", "receipt_2.png", "receipt_3.png"]
