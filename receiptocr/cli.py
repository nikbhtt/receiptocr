"""Command line: `receiptocr scan`, `receiptocr parse-text` and `receiptocr synth`."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import report
from .parse import parse_receipt

IMAGE_EXT = {".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp", ".webp"}


def _collect(paths: list[str]) -> list[Path]:
    files: list[Path] = []
    for p in map(Path, paths):
        if p.is_dir():
            files += sorted(f for f in p.rglob("*") if f.suffix.lower() in IMAGE_EXT)
        elif p.exists():
            files.append(p)
        else:
            print(f"warning: {p} not found", file=sys.stderr)
    return files


def _emit(results, fmt: str, out: str | None) -> None:
    if fmt == "csv":
        summary, items = report.to_csv(results)
        if out:
            Path(out).write_text(summary, encoding="utf-8")
            items_path = Path(out).with_name(Path(out).stem + "_items.csv")
            items_path.write_text(items, encoding="utf-8")
            print(f"wrote {out} and {items_path}", file=sys.stderr)
            return
        text = summary
    elif fmt == "md":
        text = report.to_markdown(results)
    else:
        text = report.to_json(results)
    if out:
        Path(out).write_text(text, encoding="utf-8")
        print(f"wrote {out}", file=sys.stderr)
    else:
        sys.stdout.write(text)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="receiptocr", description="Receipt images to structured, checked data.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("scan", "parse-text"):
        s = sub.add_parser(name)
        s.add_argument("paths", nargs="+", help="images or folders" if name == "scan" else "OCR text files")
        s.add_argument("--format", choices=["json", "csv", "md"], default="json")
        s.add_argument("--out")
        s.add_argument("--monthfirst", action="store_true", help="read 03/04/2026 as March 4 (US style)")
        s.add_argument("--min-confidence", type=float, default=60.0)
        s.add_argument("--strict", action="store_true", help="exit 1 if any receipt needs review")
        if name == "scan":
            s.add_argument("--no-preprocess", action="store_true")
            s.add_argument("--no-retry", action="store_true", help="do not re-OCR when the maths does not add up")
    sy = sub.add_parser("synth", help="write sample receipt images for demos and tests")
    sy.add_argument("outdir")
    sy.add_argument("--noise", type=float, default=0.0)
    args = ap.parse_args(argv)

    if args.cmd == "synth":
        from .synth import render, sample_specs
        out = Path(args.outdir)
        out.mkdir(parents=True, exist_ok=True)
        for i, spec in enumerate(sample_specs(), 1):
            path = out / f"receipt_{i}.png"
            render(spec, noise=args.noise, seed=i).save(path)
            print(path)
        return 0

    results = []
    if args.cmd == "scan":
        from . import scan
        from .ocr import TesseractNotFound
        files = _collect(args.paths)
        if not files:
            print("no images found", file=sys.stderr)
            return 2
        try:
            for f in files:
                r = scan(f, dayfirst=not args.monthfirst, min_confidence=args.min_confidence,
                         preprocess=not args.no_preprocess, retry=not args.no_retry)
                results.append((f.name, r.to_dict()))
        except TesseractNotFound as e:
            print(f"error: {e}", file=sys.stderr)
            return 2
    else:
        for f in map(Path, args.paths):
            lines = f.read_text(encoding="utf-8").splitlines()
            r = parse_receipt(lines, dayfirst=not args.monthfirst, min_confidence=args.min_confidence)
            results.append((f.name, r.to_dict()))
    _emit(results, args.format, args.out)
    if args.strict and any(d["status"] != "ok" for _, d in results):
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
