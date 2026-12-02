"""The checks.

Every supplier bill in the purchase register is compared with three things:
the purchase order it quotes, the goods actually received against that order,
and the supplier's own filing as it appears in GSTR-2B. Anything that does not
tie up becomes one exception with a reason, a rupee figure and who should act.

The demo reports differences. Whether input tax credit can be claimed on a
bill is a decision for the business's accountant, not for this tool.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

import pandas as pd

# Reasons
DUPLICATE = "Bill entered twice"
ARITHMETIC = "Bill arithmetic does not add up"
NO_PO = "No purchase order quoted"
PO_NOT_FOUND = "Purchase order not found"
ITEM_NOT_ON_PO = "Item not on the purchase order"
RATE_ABOVE_PO = "Billed above the order rate"
OVER_ORDERED = "Billed more than ordered"
OVER_RECEIVED = "Billed more than received"
NOTHING_RECEIVED = "Billed, nothing received yet"
NOT_IN_2B = "Not in GSTR-2B"
DIFFERS_FROM_2B = "Value differs from GSTR-2B"
NOT_IN_BOOKS = "In GSTR-2B but not in the books"

# Who acts
CREDIT = "Ask supplier for a credit note"
HOLD = "Hold payment until goods arrive"
CHASE = "Ask supplier to file or correct"
REMOVE = "Remove the duplicate entry"
CHECK = "Check internally"
SUPPLIER_ACTIONS = [CREDIT, HOLD, CHASE]
ACTIONS = [CREDIT, HOLD, CHASE, REMOVE, CHECK]

# Checks
BOOKS, ORDER, RECEIPT, GSTR2B = "Books", "Order", "Receipt", "GSTR-2B"

TOLERANCE = 1.0  # rupees; rounding differences below this are ignored

EXCEPTION_COLUMNS = ["bill_no", "bill_date", "supplier", "check", "reason", "action", "amount", "itc", "detail"]


def norm_bill(value: str) -> str:
    """'KT/0112', 'kt-112' and 'KT 112' are the same bill number."""
    parts = re.findall(r"[A-Za-z]+|\d+", str(value).upper())
    return "".join(str(int(part)) if part.isdigit() else part for part in parts)


def _key(gstin: pd.Series, bill_no: pd.Series) -> pd.Series:
    return gstin.str.upper() + "|" + bill_no.map(norm_bill)


def _num(value: float) -> str:
    return f"{value:,.2f}".rstrip("0").rstrip(".")


@dataclass
class Result:
    summary: dict
    exceptions: pd.DataFrame
    bills: pd.DataFrame
    suppliers: pd.DataFrame

    def by_reason(self) -> pd.DataFrame:
        if self.exceptions.empty:
            return pd.DataFrame(columns=["reason", "action", "bills", "amount", "itc"])
        grouped = (
            self.exceptions.groupby(["reason", "action"], as_index=False)
            .agg(bills=("bill_no", "nunique"), amount=("amount", "sum"), itc=("itc", "sum"))
            .sort_values(["amount", "itc"], ascending=False)
        )
        return grouped.reset_index(drop=True)


def reconcile(orders: pd.DataFrame, receipts: pd.DataFrame, register: pd.DataFrame, gstr2b: pd.DataFrame) -> Result:
    register = register.copy()
    register["bill_key"] = _key(register["supplier_gstin"], register["bill_no"])
    found: list[dict] = []

    def add(key, bill_no, bill_date, supplier, check, reason, action, amount=0.0, itc=0.0, detail=""):
        found.append({
            "bill_key": key, "bill_no": bill_no, "bill_date": bill_date, "supplier": supplier, "check": check,
            "reason": reason, "action": action, "amount": round(float(amount), 2), "itc": round(float(itc), 2), "detail": detail,
        })

    # ---- 1. The same bill entered under two vouchers ----
    first_voucher = register.drop_duplicates("bill_key").set_index("bill_key")["voucher_no"]
    is_repeat = register["voucher_no"] != register["bill_key"].map(first_voucher)
    for voucher, lines in register[is_repeat].groupby("voucher_no", sort=False):
        head = lines.iloc[0]
        add(
            head["bill_key"], head["bill_no"], head["bill_date"], head["supplier"], BOOKS, DUPLICATE, REMOVE,
            amount=lines["total"].sum(), itc=lines["gst_amount"].sum(),
            detail=f"Voucher {voucher} repeats voucher {first_voucher[head['bill_key']]} for the same supplier bill.",
        )
    books = register[~is_repeat].sort_values(["bill_date", "voucher_no"], kind="stable")

    # ---- 2. Each bill line against its own arithmetic, the order and the goods received ----
    po_lines = {(row.po_no, row.item_code): row for row in orders.itertuples()}
    po_numbers = set(orders["po_no"])
    received = receipts.groupby(["po_no", "item_code"])["qty_received"].sum().to_dict() if not receipts.empty else {}
    billed: dict[tuple, float] = {}

    for line in books.itertuples():
        where = (line.bill_key, line.bill_no, line.bill_date, line.supplier)

        expected_taxable = line.qty * line.rate
        expected_gst = line.taxable_value * line.gst_pct / 100
        if abs(expected_taxable - line.taxable_value) > TOLERANCE:
            add(*where, BOOKS, ARITHMETIC, CHECK, amount=abs(expected_taxable - line.taxable_value),
                detail=f"{line.item_code}: {_num(line.qty)} x {_num(line.rate)} is {_num(expected_taxable)}, but the taxable value entered is {_num(line.taxable_value)}.")
        elif abs(expected_gst - line.gst_amount) > TOLERANCE:
            add(*where, BOOKS, ARITHMETIC, CHECK, itc=abs(expected_gst - line.gst_amount),
                detail=f"{line.item_code}: GST at {_num(line.gst_pct)}% on {_num(line.taxable_value)} is {_num(expected_gst)}, but {_num(line.gst_amount)} is entered.")

        if not line.po_no:
            add(*where, ORDER, NO_PO, CHECK, amount=line.taxable_value, detail=f"{line.item_code}: the bill quotes no purchase order, so it cannot be checked against one.")
            continue
        if line.po_no not in po_numbers:
            add(*where, ORDER, PO_NOT_FOUND, CHECK, amount=line.taxable_value, detail=f"{line.item_code}: order {line.po_no} is not in the purchase order file.")
            continue
        key = (line.po_no, line.item_code)
        if key not in po_lines:
            add(*where, ORDER, ITEM_NOT_ON_PO, CHECK, amount=line.taxable_value, detail=f"{line.item_code} ({line.item}) was not ordered on {line.po_no}.")
            continue

        po = po_lines[key]
        if line.rate - po.rate > 0.005:
            add(*where, ORDER, RATE_ABOVE_PO, CREDIT, amount=(line.rate - po.rate) * line.qty,
                detail=f"{line.item_code}: billed at {_num(line.rate)}, ordered at {_num(po.rate)} on {line.po_no}, for {_num(line.qty)} units.")

        before = billed.get(key, 0.0)
        after = before + line.qty
        billed[key] = after
        got = float(received.get(key, 0.0))
        beyond_received = max(0.0, after - max(got, before))
        beyond_ordered = max(0.0, after - max(float(po.qty), before))
        if beyond_received > 0:
            if got == 0:
                add(*where, RECEIPT, NOTHING_RECEIVED, HOLD, amount=beyond_received * line.rate,
                    detail=f"{line.item_code}: {_num(line.qty)} billed on {line.po_no}, and no goods receipt is recorded.")
            else:
                add(*where, RECEIPT, OVER_RECEIVED, HOLD, amount=beyond_received * line.rate,
                    detail=f"{line.item_code}: {_num(after)} billed so far on {line.po_no}, {_num(got)} received. {_num(beyond_received)} not yet received.")
        if beyond_ordered > 0:
            # Units already counted under the receipt check are not counted again here.
            add(*where, ORDER, OVER_ORDERED, CHECK, amount=max(0.0, beyond_ordered - beyond_received) * line.rate,
                detail=f"{line.item_code}: {_num(after)} billed so far on {line.po_no}, {_num(po.qty)} ordered.")

    # ---- 3. Each bill against the supplier's filing in GSTR-2B ----
    book_bills = books.groupby("bill_key", sort=False).agg(
        bill_no=("bill_no", "first"), bill_date=("bill_date", "first"), supplier=("supplier", "first"),
        supplier_gstin=("supplier_gstin", "first"), taxable=("taxable_value", "sum"), gst=("gst_amount", "sum"), total=("total", "sum"),
    )
    filed = gstr2b.copy()
    if filed.empty:
        filed_bills = pd.DataFrame(columns=["bill_no", "bill_date", "supplier", "taxable", "tax"])
    else:
        filed["bill_key"] = _key(filed["supplier_gstin"], filed["bill_no"])
        filed_bills = filed.groupby("bill_key", sort=False).agg(
            bill_no=("bill_no", "first"), bill_date=("bill_date", "first"), supplier=("supplier", "first"),
            taxable=("taxable_value", "sum"), tax=("tax_amount", "sum"),
        )

    itc_at_risk = 0.0
    itc_not_in_books = 0.0
    status_2b: dict[str, str] = {}
    for key, bill in book_bills.iterrows():
        where = (key, bill["bill_no"], bill["bill_date"], bill["supplier"])
        if key not in filed_bills.index:
            status_2b[key] = "Missing"
            itc_at_risk += bill["gst"]
            add(*where, GSTR2B, NOT_IN_2B, CHASE, itc=bill["gst"], detail=f"GST of {_num(bill['gst'])} on this bill does not appear in GSTR-2B. The supplier may not have filed it.")
            continue
        theirs = filed_bills.loc[key]
        tax_gap = bill["gst"] - theirs["tax"]
        if abs(tax_gap) > TOLERANCE or abs(bill["taxable"] - theirs["taxable"]) > TOLERANCE:
            status_2b[key] = "Differs"
            if tax_gap > 0:
                itc_at_risk += tax_gap
            add(*where, GSTR2B, DIFFERS_FROM_2B, CHASE if tax_gap > 0 else CHECK, itc=abs(tax_gap),
                detail=f"Books: taxable {_num(bill['taxable'])}, GST {_num(bill['gst'])}. GSTR-2B: taxable {_num(theirs['taxable'])}, GST {_num(theirs['tax'])}.")
        else:
            status_2b[key] = "Matches"
    for key, theirs in filed_bills.iterrows():
        if key not in book_bills.index:
            itc_not_in_books += theirs["tax"]
            add(key, theirs["bill_no"], theirs["bill_date"], theirs["supplier"], GSTR2B, NOT_IN_BOOKS, CHECK, itc=theirs["tax"],
                detail=f"The supplier filed this bill (taxable {_num(theirs['taxable'])}, GST {_num(theirs['tax'])}), but it is not in the purchase register.")

    # ---- Results ----
    exceptions = pd.DataFrame(found, columns=["bill_key", *EXCEPTION_COLUMNS])
    issues = exceptions.groupby("bill_key").size() if not exceptions.empty else pd.Series(dtype=int)

    bills = book_bills.reset_index()
    bills["gstr2b"] = bills["bill_key"].map(status_2b)
    bills["issues"] = bills["bill_key"].map(issues).fillna(0).astype(int)
    bills["status"] = bills["issues"].map(lambda count: "Clean" if count == 0 else f"{count} issue{'s' if count > 1 else ''}")
    bills = bills[["bill_no", "bill_date", "supplier", "taxable", "gst", "total", "gstr2b", "status"]].sort_values(["bill_date", "bill_no"]).reset_index(drop=True)

    to_call = exceptions[exceptions["action"].isin(SUPPLIER_ACTIONS)]
    if to_call.empty:
        suppliers = pd.DataFrame(columns=["supplier", "bills", "issues", "amount", "itc", "ask"])
    else:
        suppliers = (
            to_call.groupby("supplier", as_index=False)
            .agg(bills=("bill_no", "nunique"), issues=("reason", "size"), amount=("amount", "sum"), itc=("itc", "sum"),
                 ask=("action", lambda actions: "; ".join(a for a in SUPPLIER_ACTIONS if a in set(actions))))
        )
        suppliers["_size"] = suppliers["amount"] + suppliers["itc"]
        suppliers = suppliers.sort_values("_size", ascending=False).drop(columns="_size").reset_index(drop=True)

    def total_for(*actions: str) -> float:
        return round(float(exceptions.loc[exceptions["action"].isin(actions), "amount"].sum()), 2)

    summary = {
        "bills_total": int(len(book_bills)),
        "bills_clean": int(bills["status"].eq("Clean").sum()),
        "bills_with_exceptions": int(bills["status"].ne("Clean").sum()),
        "purchase_value": round(float(book_bills["total"].sum()), 2),
        "duplicate_value": total_for(REMOVE),
        "overbilled": total_for(CREDIT),
        "payment_to_hold": total_for(HOLD),
        "itc_at_risk": round(float(itc_at_risk), 2),
        "itc_not_in_books": round(float(itc_not_in_books), 2),
        "suppliers_to_call": int(len(suppliers)),
        "exceptions": int(len(exceptions)),
    }
    return Result(summary=summary, exceptions=exceptions.drop(columns="bill_key"), bills=bills, suppliers=suppliers)
