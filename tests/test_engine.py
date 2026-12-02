"""The check must find every planted problem in the sample data, and nothing else."""

import io
from pathlib import Path

import pandas as pd
import pytest

from purchase_control import engine, export, loader

SAMPLE = Path(__file__).resolve().parent.parent / "sample_data"


def load_sample():
    return (
        loader.load_orders(SAMPLE / "purchase_orders.csv"),
        loader.load_receipts(SAMPLE / "goods_received.csv"),
        loader.load_register(SAMPLE / "purchase_register.csv"),
        loader.load_gstr2b(SAMPLE / "gstr2b.csv"),
    )


@pytest.fixture(scope="module")
def result():
    return engine.reconcile(*load_sample())


def test_finds_exactly_the_planted_problems(result):
    key = pd.read_csv(SAMPLE / "answer_key.csv", dtype=str)
    expected = sorted((engine.norm_bill(row.bill_no), row.reason) for row in key.itertuples())
    found = sorted((engine.norm_bill(row.bill_no), row.reason) for row in result.exceptions.itertuples())
    assert found == expected


def test_every_kind_of_problem_is_in_the_sample(result):
    assert set(result.exceptions["reason"]) == {
        engine.DUPLICATE, engine.ARITHMETIC, engine.NO_PO, engine.ITEM_NOT_ON_PO, engine.RATE_ABOVE_PO, engine.OVER_ORDERED,
        engine.OVER_RECEIVED, engine.NOTHING_RECEIVED, engine.NOT_IN_2B, engine.DIFFERS_FROM_2B, engine.NOT_IN_BOOKS,
    }


def test_bill_numbers_written_differently_are_the_same_bill():
    assert engine.norm_bill("KT/0112") == engine.norm_bill("kt-112") == engine.norm_bill(" KT 112 ") == "KT112"
    assert engine.norm_bill("KT/0112") != engine.norm_bill("KT/0113")
    assert engine.norm_bill("A1/007/B") == "A17B"


def test_supplier_who_writes_bill_numbers_differently_still_matches(result):
    kaveri = result.bills[result.bills["supplier"].str.startswith("Kaveri")]
    assert len(kaveri) == 6
    assert set(kaveri["gstr2b"]) == {"Matches"}


def test_duplicates_are_counted_once_everywhere(result):
    register = loader.load_register(SAMPLE / "purchase_register.csv")
    assert register["voucher_no"].nunique() == 50  # 48 bills, two entered twice
    assert result.summary["bills_total"] == 48
    duplicates = result.exceptions[result.exceptions["reason"] == engine.DUPLICATE]
    assert len(duplicates) == 2
    assert result.summary["duplicate_value"] == pytest.approx(duplicates["amount"].sum())
    # the purchase value leaves the repeated vouchers out
    assert result.summary["purchase_value"] == pytest.approx(register["total"].sum() - duplicates["amount"].sum())


def test_rupee_figures_are_worked_out_from_the_rows(result):
    orders, _, register, _ = load_sample()
    over = result.exceptions[result.exceptions["reason"] == engine.RATE_ABOVE_PO].iloc[0]
    line = register[register["bill_no"] == over["bill_no"]].iloc[0]
    po_rate = orders[(orders["po_no"] == line["po_no"]) & (orders["item_code"] == line["item_code"])]["rate"].iloc[0]
    assert over["amount"] == pytest.approx((line["rate"] - po_rate) * line["qty"], abs=0.01)

    short = result.exceptions[result.exceptions["reason"] == engine.OVER_RECEIVED]
    assert sorted(short["amount"] / register.set_index("bill_no").loc[short["bill_no"], "rate"].groupby(level=0).first().values) == pytest.approx([4, 10])

    assert result.summary["overbilled"] == pytest.approx(result.exceptions.loc[result.exceptions["action"] == engine.CREDIT, "amount"].sum())
    assert result.summary["payment_to_hold"] == pytest.approx(result.exceptions.loc[result.exceptions["action"] == engine.HOLD, "amount"].sum())


def test_gst_at_risk_is_the_tax_gstr2b_does_not_show(result):
    missing = result.exceptions[result.exceptions["reason"] == engine.NOT_IN_2B]
    assert len(missing) == 7  # six from the supplier who has not filed, one more
    differs = result.exceptions[result.exceptions["reason"] == engine.DIFFERS_FROM_2B]
    books_higher = differs[differs["action"] == engine.CHASE]
    assert len(differs) == 2 and len(books_higher) == 1
    assert result.summary["itc_at_risk"] == pytest.approx(missing["itc"].sum() + books_higher["itc"].sum())
    assert result.summary["itc_not_in_books"] == pytest.approx(2232.00)


def test_suppliers_to_call_lists_only_what_a_supplier_can_fix(result):
    suppliers = result.suppliers
    assert result.summary["suppliers_to_call"] == len(suppliers) > 0
    assert suppliers.iloc[0]["supplier"].startswith("Terai")  # has not filed at all: the largest amount
    assert suppliers.iloc[0]["ask"] == engine.CHASE and suppliers.iloc[0]["bills"] == 6
    asked = set("; ".join(suppliers["ask"]).split("; "))
    assert asked <= set(engine.SUPPLIER_ACTIONS)
    internal = result.exceptions[~result.exceptions["action"].isin(engine.SUPPLIER_ACTIONS)]
    assert suppliers["issues"].sum() == len(result.exceptions) - len(internal)


def test_bill_list_marks_clean_bills(result):
    assert len(result.bills) == 48
    clean = result.bills[result.bills["status"] == "Clean"]
    assert len(clean) == result.summary["bills_clean"]
    assert result.summary["bills_clean"] + result.summary["bills_with_exceptions"] == 48
    assert set(clean["gstr2b"]) == {"Matches"}


def test_clean_data_gives_no_exceptions():
    orders, receipts, register, _ = load_sample()
    register = register[register["po_no"] == "PO-1101"]
    bill = register.groupby(["supplier_gstin", "supplier", "bill_no", "bill_date"], as_index=False).agg(taxable_value=("taxable_value", "sum"), tax_amount=("gst_amount", "sum"))
    result = engine.reconcile(orders, receipts, register, bill)
    assert result.exceptions.empty
    assert result.summary == {**result.summary, "bills_total": 1, "bills_clean": 1, "exceptions": 0, "itc_at_risk": 0, "suppliers_to_call": 0}
    assert result.by_reason().empty and result.suppliers.empty


def test_part_bills_are_added_up_against_the_order_and_the_receipt():
    orders = loader.load_orders(io.StringIO("po_no,po_date,supplier_gstin,supplier,item_code,item,qty,rate\nPO-1,2026-11-01,06DEMOX0000A1Z0,X,A,Item A,100,10\n"))
    receipts = loader.load_receipts(io.StringIO("grn_no,grn_date,po_no,item_code,qty_received\nG1,2026-11-03,PO-1,A,60\nG2,2026-11-09,PO-1,A,30\n"))
    head = "voucher_no,bill_no,bill_date,supplier_gstin,supplier,po_no,item_code,item,qty,rate,taxable_value,gst_pct,gst_amount,total\n"
    row = "{v},{b},{d},06DEMOX0000A1Z0,X,PO-1,A,Item A,{q},10,{t},18,{g},{total}\n"
    register = loader.load_register(io.StringIO(
        head
        + row.format(v="V1", b="B1", d="2026-11-04", q=60, t=600, g=108, total=708)
        + row.format(v="V2", b="B2", d="2026-11-10", q=30, t=300, g=54, total=354)
        + row.format(v="V3", b="B3", d="2026-11-12", q=25, t=250, g=45, total=295)
    ))
    filed = loader.load_gstr2b(io.StringIO(
        "supplier_gstin,supplier,bill_no,bill_date,taxable_value,tax_amount\n"
        "06DEMOX0000A1Z0,X,B1,2026-11-04,600,108\n06DEMOX0000A1Z0,X,B2,2026-11-10,300,54\n06DEMOX0000A1Z0,X,B3,2026-11-12,250,45\n"
    ))
    found = engine.reconcile(orders, receipts, register, filed).exceptions
    # 115 billed in all: 90 received, 100 ordered. Only the third bill is at fault.
    assert set(found["bill_no"]) == {"B3"}
    by_reason = found.set_index("reason")["amount"]
    assert by_reason[engine.OVER_RECEIVED] == 250  # 25 units not received, at Rs 10
    assert by_reason[engine.OVER_ORDERED] == 0  # the same units are not counted twice


def test_bad_files_are_refused_with_a_plain_message():
    with pytest.raises(loader.InputError, match="missing column"):
        loader.load_orders(io.StringIO("po_no,po_date\nPO-1,2026-11-01\n"))
    with pytest.raises(loader.InputError, match="not a number on row 2"):
        loader.load_receipts(io.StringIO("grn_no,grn_date,po_no,item_code,qty_received\nG1,2026-11-03,PO-1,A,sixty\n"))
    with pytest.raises(loader.InputError, match="not a date"):
        loader.load_gstr2b(io.StringIO("supplier_gstin,supplier,bill_no,bill_date,taxable_value,tax_amount\nG,X,B1,04/11/2026,600,108\n"))
    with pytest.raises(loader.InputError, match="no rows"):
        loader.load_register(io.StringIO("voucher_no,bill_no,bill_date,supplier_gstin,supplier,po_no,item_code,item,qty,rate,taxable_value,gst_pct,gst_amount,total\n"))


def test_excel_report_has_every_sheet(result):
    sheets = pd.read_excel(io.BytesIO(export.to_excel(result)), sheet_name=None)
    assert list(sheets) == ["Summary", "Suppliers to call", "By reason", "Exceptions", "Bills"]
    assert len(sheets["Exceptions"]) == len(result.exceptions)
    assert len(sheets["Bills"]) == 48
