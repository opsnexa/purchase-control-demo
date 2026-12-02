"""Purchase Control: an Opsnexa demonstration.

Run with:  python -m streamlit run streamlit_app.py
"""

from pathlib import Path

import streamlit as st

from purchase_control import engine, export, loader

SAMPLE = Path(__file__).parent / "sample_data"
MONEY = st.column_config.NumberColumn(format="₹%.2f")
DAY = st.column_config.DateColumn(format="D MMM YYYY")

st.set_page_config(page_title="Purchase Control", page_icon=":material/rule:", layout="wide")
st.session_state.setdefault("result", None)


def rupees(amount: float) -> str:
    return f"₹{amount:,.0f}"


def run_check(orders, receipts, register, gstr2b) -> None:
    try:
        st.session_state.result = engine.reconcile(
            loader.load_orders(orders),
            loader.load_receipts(receipts),
            loader.load_register(register),
            loader.load_gstr2b(gstr2b),
        )
        st.session_state.error = None
    except loader.InputError as problem:
        st.session_state.result = None
        st.session_state.error = str(problem)


st.title("Purchase Control")
st.caption(
    "Checks every supplier bill against the purchase order, the goods actually received and "
    "GSTR-2B, and gives one list of what does not match and which suppliers to call."
)

with st.expander("Use your own files", icon=":material/upload_file:"):
    st.caption(
        "Four files in this demo's layout. The sample files in the sample_data folder show the "
        "columns. Exports from accounting software and the GST portal need mapping to this layout first."
    )
    left, right = st.columns(2)
    orders_file = left.file_uploader("Purchase orders (CSV)", type="csv")
    receipts_file = right.file_uploader("Goods received (CSV)", type="csv")
    register_file = left.file_uploader("Purchase register (CSV)", type="csv")
    gstr2b_file = right.file_uploader("GSTR-2B (CSV)", type="csv")
    ready = all([orders_file, receipts_file, register_file, gstr2b_file])
    if st.button("Check my files", type="primary", icon=":material/play_arrow:", disabled=not ready):
        run_check(orders_file, receipts_file, register_file, gstr2b_file)

if st.button("Run on sample data", icon=":material/science:"):
    run_check(
        SAMPLE / "purchase_orders.csv",
        SAMPLE / "goods_received.csv",
        SAMPLE / "purchase_register.csv",
        SAMPLE / "gstr2b.csv",
    )

if st.session_state.get("error"):
    st.error(st.session_state.error, title="The files could not be checked", icon=":material/error:")

result = st.session_state.result
if result is None:
    st.info(
        "The sample is one month of purchases for a fictional manufacturer buying from eight "
        "fictional suppliers. Known problems are planted in it: bills entered twice, rates above "
        "the order, goods billed but not received, a supplier who has not filed, and values that "
        "differ from GSTR-2B.",
        title="Nothing checked yet",
        icon=":material/info:",
    )
    st.stop()

summary = result.summary
st.caption(
    f"Purchases of {rupees(summary['purchase_value'])} in the register. "
    f"{summary['bills_clean']} of {summary['bills_total']} bills have nothing to raise. "
    f"{summary['bills_with_exceptions']} need a look, with {summary['exceptions']} exceptions in all."
)

with st.container(horizontal=True):
    st.metric("Bills checked", summary["bills_total"], border=True)
    st.metric("Entered twice", rupees(summary["duplicate_value"]), border=True)
    st.metric("Billed above order rate", rupees(summary["overbilled"]), border=True)
    st.metric("Billed, not received", rupees(summary["payment_to_hold"]), border=True)
    st.metric("GST not in GSTR-2B", rupees(summary["itc_at_risk"]), border=True)

call_tab, reason_tab, exceptions_tab, bills_tab = st.tabs(
    [
        f":material/call: Suppliers to call ({summary['suppliers_to_call']})",
        ":material/summarize: By reason",
        f":material/report: Exceptions ({summary['exceptions']})",
        ":material/receipt_long: All bills",
    ]
)

with call_tab:
    if result.suppliers.empty:
        st.success("No supplier needs a call this month.", icon=":material/check_circle:")
    else:
        st.dataframe(
            result.suppliers.rename(
                columns={
                    "supplier": "Supplier", "bills": "Bills", "issues": "Issues", "amount": "Amount to recover or hold",
                    "itc": "GST affected", "ask": "What to ask for",
                }
            ),
            hide_index=True,
            column_config={"Amount to recover or hold": MONEY, "GST affected": MONEY},
            alt="Each supplier to call, with the number of bills, the rupee amount, the GST affected and what to ask for",
        )
        st.caption(
            "Only matters a supplier can put right are listed here. Duplicate entries and bills "
            "without an order are in the Exceptions tab, for your own team."
        )

with reason_tab:
    by_reason = result.by_reason()
    if by_reason.empty:
        st.success("Every bill matches its order, its receipt and GSTR-2B.", icon=":material/check_circle:")
    else:
        left, right = st.columns([3, 2])
        with left:
            st.dataframe(
                by_reason.rename(
                    columns={"reason": "Reason", "action": "What to do", "bills": "Bills", "amount": "Amount", "itc": "GST affected"}
                ),
                hide_index=True,
                column_config={"Amount": MONEY, "GST affected": MONEY},
                alt="Number of bills, rupee amount and GST affected for each reason a bill did not match",
            )
        with right:
            chart = by_reason.assign(rupees=by_reason["amount"] + by_reason["itc"])
            st.bar_chart(
                chart[chart["rupees"] > 0],
                x="reason",
                y="rupees",
                horizontal=True,
                sort="-rupees",
                x_label="Rupees (amount plus GST affected)",
                y_label="",
                height=380,
                alt="Bar chart of rupees by reason, largest first",
            )
        st.caption(
            "Amount is the value billed that the order or the receipt does not support. GST affected "
            "is tax that differs between your books and GSTR-2B. This demo shows the differences; "
            "whether credit can be claimed on a bill is for your accountant to decide."
        )

with exceptions_tab:
    chosen = st.pills("Show", engine.ACTIONS, selection_mode="multi", default=engine.ACTIONS)
    shown = result.exceptions[result.exceptions["action"].isin(chosen or engine.ACTIONS)]
    st.dataframe(
        shown.rename(
            columns={
                "bill_no": "Bill", "bill_date": "Bill date", "supplier": "Supplier", "check": "Checked against",
                "reason": "Reason", "action": "What to do", "amount": "Amount", "itc": "GST affected", "detail": "Explanation",
            }
        ),
        hide_index=True,
        column_config={"Amount": MONEY, "GST affected": MONEY, "Bill date": DAY},
        alt="Each exception with its bill, supplier, reason, amount and explanation",
    )

with bills_tab:
    st.dataframe(
        result.bills.rename(
            columns={
                "bill_no": "Bill", "bill_date": "Bill date", "supplier": "Supplier", "taxable": "Taxable value",
                "gst": "GST", "total": "Total", "gstr2b": "GSTR-2B", "status": "Status",
            }
        ),
        hide_index=True,
        column_config={"Taxable value": MONEY, "GST": MONEY, "Total": MONEY, "Bill date": DAY},
        alt="Every bill with its value, whether it matches GSTR-2B and its status",
    )

st.download_button(
    "Download the full report (Excel)",
    data=export.to_excel(result),
    file_name="purchase-control.xlsx",
    mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    icon=":material/download:",
)
