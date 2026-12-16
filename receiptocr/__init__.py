"""receiptocr: receipt images to structured, checked data."""
from .parse import Flag, LineItem, Receipt, parse_receipt

__all__ = ["Flag", "LineItem", "Receipt", "parse_receipt", "scan"]
__version__ = "0.1.0"


def scan(path, dayfirst: bool = True, min_confidence: float = 60.0, preprocess: bool = True,
         retry: bool = True) -> Receipt:
    """OCR one receipt image and parse it.

    The receipt's own arithmetic is the quality check: if the items, tax and
    total don't reconcile, the image is OCR'd again with a different cleanup
    (black/white threshold, then no cleanup) and the reading with the fewest
    errors wins. `receipt.ocr_variant` records which one was used.
    """
    from .ocr import VARIANTS, ocr_image

    variants = VARIANTS if (retry and preprocess) else (("gray",) if preprocess else ("raw",))
    best = None
    for variant in variants:
        lines = ocr_image(path, variant=variant)
        r = parse_receipt([(ln.text, ln.confidence) for ln in lines], dayfirst=dayfirst,
                          min_confidence=min_confidence)
        r.ocr_variant = variant
        errors = sum(f.severity == "error" for f in r.flags)
        if best is None or errors < best[0]:
            best = (errors, r)
        if errors == 0:
            break
    return best[1]
