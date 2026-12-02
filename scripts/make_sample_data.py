"""Write the fictional sample files and the answer key.

Everything here is invented: the buyer, the suppliers, their GSTINs (which use
the letters DEMO and do not pass the real checksum), the items and the prices.
Known problems are planted on purpose, and `answer_key.csv` lists each one so
the tests can prove the check finds exactly those and nothing else.

Run from the project folder:  python scripts/make_sample_data.py
"""

from __future__ import annotations

import csv
from datetime import date, timedelta
from pathlib import Path

OUT = Path(__file__).resolve().parent.parent / "sample_data"

SUPPLIERS = [
    ("Kaveri Tools (demo)", "06DEMOK0001A1Z0", "KT"),
    ("Shivalik Fasteners (demo)", "06DEMOS0002B1Z0", "SF"),
    ("Sutlej Rubber Works (demo)", "03DEMOR0003C1Z0", "SR"),
    ("Aravali Packaging (demo)", "08DEMOA0004D1Z0", "AP"),
    ("Yamuna Steel Traders (demo)", "07DEMOY0005E1Z0", "YS"),
    ("Doab Electricals (demo)", "09DEMOD0006F1Z0", "DE"),
    ("Malwa Chemicals (demo)", "23DEMOM0007G1Z0", "MC"),
    ("Terai Bearings (demo)", "05DEMOT0008H1Z0", "TB"),  # has not filed: none of its bills are in GSTR-2B
]

ITEMS = [
    ("FAS-M8", "Hex bolt M8 x 40", 4.20, 18),
    ("FAS-M10", "Hex bolt M10 x 50", 7.80, 18),
    ("BRG-6204", "Ball bearing 6204", 142.00, 18),
    ("RUB-ORG", "O-ring 40 mm", 6.50, 18),
    ("PKG-BOX", "Corrugated box 5-ply", 38.00, 12),
    ("STL-ROD", "MS round bar 12 mm (kg)", 61.50, 18),
    ("ELC-CBL", "Copper cable 2.5 sq mm (m)", 29.00, 18),
    ("CHM-LUB", "Cutting oil (litre)", 185.00, 18),
    ("PKG-TAP", "BOPP tape roll", 42.00, 12),
    ("TLS-DRL", "HSS drill bit 8 mm", 96.00, 18),
]

MONTH_START = date(2026, 11, 1)
PO_COUNT = 48
NOT_FILED = 7  # index into SUPPLIERS

# Planted problems, by purchase order index.
RATE_ABOVE = {3: 1.06, 11: 1.04, 27: 1.08}
SHORT_RECEIPT = {5: 10, 19: 4}
NO_RECEIPT = {8}
ORDERED_LESS = {14: 20}
NO_PO_QUOTED = {22}
ITEM_SWAPPED = {30}
WRONG_GST = {16}
DUPLICATE_SAME = {6}
DUPLICATE_REFORMATTED = {24}
MISSING_FROM_2B = {33}
LESS_IN_2B = {36: 1000.00}
MORE_TAX_IN_2B = {41: 180.00}


def money(value: float) -> str:
    return f"{value:.2f}"


def main() -> None:
    orders, receipts, register, filed, answers = [], [], [], [], []
    voucher = 0

    def next_voucher() -> str:
        nonlocal voucher
        voucher += 1
        return f"PV-{voucher:04d}"

    for i in range(PO_COUNT):
        name, gstin, prefix = SUPPLIERS[i % len(SUPPLIERS)]
        po_no = f"PO-{1101 + i}"
        po_date = MONTH_START + timedelta(days=i % 18)
        grn_date = po_date + timedelta(days=3 + i % 3)
        bill_date = grn_date + timedelta(days=i % 2)
        bill_no = f"{prefix}/{112 + i * 3:04d}"

        line_count = 2 if i % 5 == 0 else 1
        lines = []
        for n in range(line_count):
            code, item, rate, gst = ITEMS[(i * 3 + n * 4) % len(ITEMS)]
            qty = 40 + ((i * 7 + n * 13) % 9) * 20
            lines.append({"code": code, "item": item, "rate": rate, "gst": gst, "qty": qty})

        bill_lines = []
        for n, line in enumerate(lines):
            first = n == 0
            ordered = line["qty"] - (ORDERED_LESS.get(i, 0) if first else 0)
            orders.append([po_no, po_date, gstin, name, line["code"], line["item"], ordered, money(line["rate"])])

            got = line["qty"] - (SHORT_RECEIPT.get(i, 0) if first else 0)
            if i not in NO_RECEIPT:
                receipts.append([f"GRN-{2201 + len(receipts)}", grn_date, po_no, line["code"], got])

            code, item, rate, gst = line["code"], line["item"], line["rate"], line["gst"]
            if first and i in RATE_ABOVE:
                rate = round(rate * RATE_ABOVE[i], 2)
            if first and i in ITEM_SWAPPED:
                code, item, rate, gst = ITEMS[(i * 3 + 5) % len(ITEMS)]
            taxable = round(line["qty"] * rate, 2)
            gst_amount = round(taxable * gst / 100, 2)
            if first and i in WRONG_GST:
                gst_amount = round(taxable * (gst + 10) / 100, 2)  # tax worked out at the wrong rate
            bill_lines.append({
                "po_no": "" if i in NO_PO_QUOTED else po_no, "code": code, "item": item, "qty": line["qty"], "rate": rate,
                "taxable": taxable, "gst": gst, "gst_amount": gst_amount, "total": round(taxable + gst_amount, 2),
            })

        def enter(number: str) -> None:
            v = next_voucher()
            for b in bill_lines:
                register.append([v, number, bill_date, gstin, name, b["po_no"], b["code"], b["item"], b["qty"], money(b["rate"]),
                                 money(b["taxable"]), b["gst"], money(b["gst_amount"]), money(b["total"])])

        enter(bill_no)
        if i in DUPLICATE_SAME:
            enter(bill_no)
        if i in DUPLICATE_REFORMATTED:
            enter(bill_no.replace("/0", "-").replace("/", "-"))  # the same bill typed a second time, differently

        taxable = round(sum(b["taxable"] for b in bill_lines), 2)
        tax = round(sum(b["gst_amount"] for b in bill_lines), 2)
        in_2b = i % len(SUPPLIERS) != NOT_FILED and i not in MISSING_FROM_2B
        if in_2b:
            if i in LESS_IN_2B:
                share = LESS_IN_2B[i] / taxable
                taxable, tax = round(taxable - LESS_IN_2B[i], 2), round(tax * (1 - share), 2)
            if i in MORE_TAX_IN_2B:
                tax = round(tax + MORE_TAX_IN_2B[i], 2)
            # Supplier 0 writes its bill numbers differently in its own filing; they are still the same bills.
            filed_no = f"{prefix}-{112 + i * 3}" if i % len(SUPPLIERS) == 0 else bill_no
            filed.append([gstin, name, filed_no, bill_date, money(taxable), money(tax)])

        planted = []
        if i in RATE_ABOVE:
            planted.append("Billed above the order rate")
        if i in SHORT_RECEIPT:
            planted.append("Billed more than received")
        if i in NO_RECEIPT:
            planted.append("Billed, nothing received yet")
        if i in ORDERED_LESS:
            planted.append("Billed more than ordered")
        if i in NO_PO_QUOTED:
            planted.append("No purchase order quoted")
        if i in ITEM_SWAPPED:
            planted.append("Item not on the purchase order")
        if i in WRONG_GST:
            planted.append("Bill arithmetic does not add up")
        if i in DUPLICATE_SAME or i in DUPLICATE_REFORMATTED:
            planted.append("Bill entered twice")
        if not in_2b:
            planted.append("Not in GSTR-2B")
        if i in LESS_IN_2B or i in MORE_TAX_IN_2B:
            planted.append("Value differs from GSTR-2B")
        answers += [[bill_no, name, reason] for reason in planted]

    # A bill the supplier filed that never reached the books.
    stray = ["03DEMOR0003C1Z0", "Sutlej Rubber Works (demo)", "SR/0990", date(2026, 11, 21), "12400.00", "2232.00"]
    filed.append(stray)
    answers.append([stray[2], stray[1], "In GSTR-2B but not in the books"])

    OUT.mkdir(exist_ok=True)
    files = {
        "purchase_orders.csv": (["po_no", "po_date", "supplier_gstin", "supplier", "item_code", "item", "qty", "rate"], orders),
        "goods_received.csv": (["grn_no", "grn_date", "po_no", "item_code", "qty_received"], receipts),
        "purchase_register.csv": (["voucher_no", "bill_no", "bill_date", "supplier_gstin", "supplier", "po_no", "item_code", "item", "qty", "rate",
                                   "taxable_value", "gst_pct", "gst_amount", "total"], register),
        "gstr2b.csv": (["supplier_gstin", "supplier", "bill_no", "bill_date", "taxable_value", "tax_amount"], filed),
        "answer_key.csv": (["bill_no", "supplier", "reason"], answers),
    }
    for filename, (header, rows) in files.items():
        with open(OUT / filename, "w", newline="", encoding="utf-8") as handle:
            writer = csv.writer(handle)
            writer.writerow(header)
            writer.writerows(rows)
        print(f"{filename}: {len(rows)} rows")


if __name__ == "__main__":
    main()
