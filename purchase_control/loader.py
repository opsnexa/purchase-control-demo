"""Read and validate the four input files.

The column layout is this demo's own. Accounting software and the GST portal
each export in their own layout, so a client project starts by mapping their
exports onto these columns. The GSTR-2B file here is a simplified table, not
the portal's own download format.
"""

from __future__ import annotations

import pandas as pd

ORDER_COLUMNS = ["po_no", "po_date", "supplier_gstin", "supplier", "item_code", "item", "qty", "rate"]
RECEIPT_COLUMNS = ["grn_no", "grn_date", "po_no", "item_code", "qty_received"]
REGISTER_COLUMNS = [
    "voucher_no", "bill_no", "bill_date", "supplier_gstin", "supplier", "po_no", "item_code", "item",
    "qty", "rate", "taxable_value", "gst_pct", "gst_amount", "total",
]
GSTR2B_COLUMNS = ["supplier_gstin", "supplier", "bill_no", "bill_date", "taxable_value", "tax_amount"]


class InputError(ValueError):
    """A problem with an uploaded file, worded for the person who uploaded it."""


def _read_csv(source, name: str, required: list[str]) -> pd.DataFrame:
    try:
        frame = pd.read_csv(source, dtype=str, keep_default_na=False)
    except Exception as exc:
        raise InputError(f"{name}: could not be read as a CSV file ({type(exc).__name__}).") from None
    frame.columns = [c.strip().lower() for c in frame.columns]
    missing = [c for c in required if c not in frame.columns]
    if missing:
        raise InputError(f"{name}: missing column(s): {', '.join(missing)}.")
    for column in frame.columns:
        frame[column] = frame[column].str.strip()
    return frame


def _numbers(frame: pd.DataFrame, columns: list[str], name: str) -> None:
    for column in columns:
        values = pd.to_numeric(frame[column], errors="coerce")
        bad = frame.index[values.isna()]
        if len(bad):
            raise InputError(f"{name}: '{column}' is not a number on row {int(bad[0]) + 2}.")
        if (values < 0).any():
            raise InputError(f"{name}: '{column}' is negative on row {int(frame.index[values < 0][0]) + 2}.")
        frame[column] = values


def _dates(frame: pd.DataFrame, column: str, name: str) -> None:
    values = pd.to_datetime(frame[column], format="%Y-%m-%d", errors="coerce")
    if values.isna().any():
        row = int(frame.index[values.isna()][0] + 2)
        raise InputError(f"{name}: '{column}' on row {row} is not a date like 2026-11-30.")
    frame[column] = values


def _not_empty(frame: pd.DataFrame, name: str) -> None:
    if frame.empty:
        raise InputError(f"{name}: the file has no rows.")


def load_orders(source) -> pd.DataFrame:
    frame = _read_csv(source, "Purchase orders", ORDER_COLUMNS)
    _not_empty(frame, "Purchase orders")
    _numbers(frame, ["qty", "rate"], "Purchase orders")
    _dates(frame, "po_date", "Purchase orders")
    repeated = frame.duplicated(["po_no", "item_code"])
    if repeated.any():
        row = frame[repeated].iloc[0]
        raise InputError(f"Purchase orders: item {row['item_code']} appears twice on order {row['po_no']}.")
    return frame


def load_receipts(source) -> pd.DataFrame:
    frame = _read_csv(source, "Goods received", RECEIPT_COLUMNS)
    if not frame.empty:
        _numbers(frame, ["qty_received"], "Goods received")
        _dates(frame, "grn_date", "Goods received")
    return frame


def load_register(source) -> pd.DataFrame:
    frame = _read_csv(source, "Purchase register", REGISTER_COLUMNS)
    _not_empty(frame, "Purchase register")
    _numbers(frame, ["qty", "rate", "taxable_value", "gst_pct", "gst_amount", "total"], "Purchase register")
    _dates(frame, "bill_date", "Purchase register")
    for column in ("voucher_no", "bill_no", "supplier_gstin"):
        if (frame[column] == "").any():
            raise InputError(f"Purchase register: '{column}' is empty on row {int(frame.index[frame[column] == ''][0]) + 2}.")
    return frame


def load_gstr2b(source) -> pd.DataFrame:
    frame = _read_csv(source, "GSTR-2B", GSTR2B_COLUMNS)
    if not frame.empty:
        _numbers(frame, ["taxable_value", "tax_amount"], "GSTR-2B")
        _dates(frame, "bill_date", "GSTR-2B")
    return frame
