"""Excel workbook: summary, who to call, exceptions and the bill list."""

from __future__ import annotations

import io

import pandas as pd

from .engine import Result

SUMMARY_LABELS = {
    "bills_total": "Supplier bills checked",
    "bills_clean": "Bills with nothing to raise",
    "bills_with_exceptions": "Bills with at least one exception",
    "purchase_value": "Purchase value in the register (Rs)",
    "duplicate_value": "Entered twice: to remove (Rs)",
    "overbilled": "Billed above the order rate (Rs)",
    "payment_to_hold": "Billed but not received: hold payment (Rs)",
    "itc_at_risk": "GST in the books that GSTR-2B does not show (Rs)",
    "itc_not_in_books": "GST in GSTR-2B for bills not in the books (Rs)",
    "suppliers_to_call": "Suppliers to call",
}


def _plain_dates(frame: pd.DataFrame) -> pd.DataFrame:
    frame = frame.copy()
    for column in frame.columns:
        if pd.api.types.is_datetime64_any_dtype(frame[column]):
            frame[column] = frame[column].dt.date
    return frame.rename(columns=lambda c: c.replace("_", " ").capitalize().replace("Itc", "GST affected").replace("Gstr2b", "GSTR-2B"))


def to_excel(result: Result) -> bytes:
    summary = pd.DataFrame([{"Item": label, "Value": result.summary[key]} for key, label in SUMMARY_LABELS.items()])
    buffer = io.BytesIO()
    with pd.ExcelWriter(buffer, engine="openpyxl") as writer:
        summary.to_excel(writer, sheet_name="Summary", index=False)
        _plain_dates(result.suppliers).to_excel(writer, sheet_name="Suppliers to call", index=False)
        _plain_dates(result.by_reason()).to_excel(writer, sheet_name="By reason", index=False)
        _plain_dates(result.exceptions).to_excel(writer, sheet_name="Exceptions", index=False)
        _plain_dates(result.bills).to_excel(writer, sheet_name="Bills", index=False)
        for sheet in writer.sheets.values():
            for cells in sheet.columns:
                width = max(len(str(cell.value or "")) for cell in cells)
                sheet.column_dimensions[cells[0].column_letter].width = min(width + 2, 70)
    return buffer.getvalue()
