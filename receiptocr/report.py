"""Write scan results as JSON, CSV (one row per receipt plus an items file) or Markdown."""
from __future__ import annotations

import csv
import io
import json

SUMMARY_FIELDS = ["file", "status", "merchant", "date", "currency", "items", "subtotal", "tax_total",
                  "discount", "total", "payment_method", "flags"]


def to_json(results: list[tuple[str, dict]]) -> str:
    return json.dumps([{"file": f, **d} for f, d in results], indent=2, ensure_ascii=False)


def to_csv(results: list[tuple[str, dict]]) -> tuple[str, str]:
    s, i = io.StringIO(), io.StringIO()
    w = csv.DictWriter(s, fieldnames=SUMMARY_FIELDS)
    w.writeheader()
    wi = csv.writer(i)
    wi.writerow(["file", "description", "quantity", "unit_price", "amount", "confidence"])
    for f, d in results:
        w.writerow({
            "file": f, "status": d["status"], "merchant": d["merchant"], "date": d["date"],
            "currency": d["currency"], "items": len(d["items"]), "subtotal": d["subtotal"],
            "tax_total": d["tax_total"], "discount": d["discount"], "total": d["total"],
            "payment_method": d["payment_method"],
            "flags": "; ".join(f"{x['code']}: {x['message']}" for x in d["flags"]),
        })
        for it in d["items"]:
            wi.writerow([f, it["description"], it["quantity"], it["unit_price"], it["amount"], it["confidence"]])
    return s.getvalue(), i.getvalue()


def to_markdown(results: list[tuple[str, dict]]) -> str:
    ok = sum(1 for _, d in results if d["status"] == "ok")
    out = ["# Receipt scan report", "", f"{len(results)} receipts: {ok} ok, {len(results) - ok} need review.", "",
           "| File | Status | Merchant | Date | Items | Tax | Total | Flags |",
           "|---|---|---|---|---|---|---|---|"]
    for f, d in results:
        flags = ", ".join(x["code"] for x in d["flags"]) or "-"
        out.append(f"| {f} | {d['status']} | {d['merchant'] or '-'} | {d['date'] or '-'} | {len(d['items'])} "
                   f"| {d['tax_total']} | {d['total'] or '-'} | {flags} |")
    for f, d in results:
        if d["flags"]:
            out += ["", f"## {f}", ""] + [f"- **{x['severity']}** {x['code']}: {x['message']}" for x in d["flags"]]
    return "\n".join(out) + "\n"
