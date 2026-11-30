# Copyright (c) 2026, Acube Innovations Pvt Ltd and contributors
# For license information, please see license.txt
"""The reports the shop read every day in myBillBook, over ERPNext's own books.

PhoneXpert ran on myBillBook for years, and its owner reads the business
through that product's reports: the same names, the same four shelves (GST,
Transaction, Item, Party), the same columns in the same order. This module is
those reports again, each one a single statement over the documents ERPNext
already keeps — nothing here is a second set of books.

Every report is declared once, in `REPORTS`: which shelf it sits on, what it
is for, the filters it offers and the function that answers it. The thirty-odd
report folders under `a3_retail_dashboard/report/` are three thin files each,
written from this table by `setup.book_reports.write_files`; a report is
changed here, not there.

Branch is applied to every one of them through `reporting.branch_conditions`,
so a counter sees its own branch and head office sees them all.
"""

import frappe
from frappe import _
from frappe.utils import add_days, cint, flt, getdate, nowdate

from a3_retail.reporting import branch_conditions, col, default_period

MODULE = "A3 Retail Dashboard"

# Roles. The ledgers are head office's; the counter reads its own sales and stock.
OFFICE = ["A3 Retail Admin", "Accounts Manager"]
SHOP = ["A3 Retail Admin", "Accounts Manager", "Branch Manager"]

# What a counter calls each document, as myBillBook named them.
VOUCHERS = {
	"Sales Invoice": "Sales Invoices",
	"Purchase Invoice": "Purchase",
	"Payment Entry": "Payment",
	"Journal Entry": "Journal",
	"Stock Entry": "Stock Movement",
	"Stock Reconciliation": "Stock Count",
	"Branch Expense": "Expense",
}

LOW_STOCK_AT = 5


# ---------------------------------------------------------------------------
# Filters, declared once and reused
# ---------------------------------------------------------------------------
def f(fieldname, label, fieldtype="Data", options=None, reqd=0, default=None):
	return {"fieldname": fieldname, "label": label, "fieldtype": fieldtype,
	        "options": options, "reqd": reqd, "default": default}


FROM = f("from_date", "From Date", "Date", reqd=1, default="week_start")
TO = f("to_date", "To Date", "Date", reqd=1, default="today")
AS_ON = f("to_date", "As On", "Date", reqd=1, default="today")
BRANCH = f("branch", "Branch", "Link", "Branch")
CUSTOMER = f("customer", "Party", "Link", "Customer")
SUPPLIER = f("supplier", "Party", "Link", "Supplier")
PARTY = f("party", "Party", "Data")
ITEM = f("item_code", "Item", "Link", "Item")
ITEM_GROUP = f("item_group", "Category", "Link", "Item Group")
CUSTOMER_GROUP = f("customer_group", "Party Category", "Link", "Customer Group")
STAFF = f("staff", "Staff", "Link", "User")
PERIOD = [FROM, TO, BRANCH]


# ---------------------------------------------------------------------------
# Plumbing
# ---------------------------------------------------------------------------
def _sql(sql, filters, alias, branch_field="branch", date_field=None, where=()):
	"""Run one statement with the period, the branch and any chosen filters."""
	branch_sql, values = branch_conditions(filters, alias, branch_field)
	conditions = branch_sql
	if date_field:
		conditions += f" and date({date_field}) between %(from_date)s and %(to_date)s"
	for clause, key in where:
		if filters.get(key) not in (None, "", 0, "0"):
			conditions += f" and {clause}"
	values.update({k: v for k, v in filters.items() if v not in (None, "")})
	values.setdefault("from_date", filters.get("from_date"))
	values.setdefault("to_date", filters.get("to_date"))
	return frappe.db.sql(sql.format(conditions=conditions), values, as_dict=True)


def _total(rows, label_field, fields, label="Total"):
	if not rows:
		return rows
	total = {label_field: label, "bold": 1}
	for field in fields:
		total[field] = sum(flt(row.get(field)) for row in rows)
	return rows + [total]


def _card(label, value, datatype="Currency"):
	return {"label": label, "value": value, "datatype": datatype, "indicator": "Blue"}


def _state(place_of_supply):
	"""'32-Kerala' → ('32', 'Kerala')."""
	code, _dash, name = (place_of_supply or "").partition("-")
	return code.strip(), name.strip()


# ---------------------------------------------------------------------------
# GST
# ---------------------------------------------------------------------------
GST_INVOICE_COLUMNS = [
	col("GSTIN", "gstin", "Data", 150),
	col("Customer Name", "party_name", "Data", 180),
	col("State Code", "state_code", "Data", 80),
	col("State Name", "state_name", "Data", 120),
	col("Invoice Number", "invoice", "Data", 150),
	col("Invoice Date", "posting_date", "Date", 100),
	col("Invoice Value", "invoice_value", "Currency", 120),
	col("Total Tax (%)", "tax_rate", "Percent", 90),
	col("Taxable Value", "taxable_value", "Currency", 120),
	col("CGST", "cgst", "Currency", 100),
	col("SGST/UTGST", "sgst", "Currency", 100),
	col("IGST", "igst", "Currency", 100),
	col("CESS", "cess", "Currency", 90),
	col("Total Tax", "total_tax", "Currency", 110),
]


def _gst_invoices(filters, doctype, returns):
	"""One row per invoice and rate: the 'invoice view' of a GST return."""
	sales = doctype == "Sales Invoice"
	gstin = "p.billing_address_gstin" if sales else "p.supplier_gstin"
	party = "p.customer_name" if sales else "p.supplier_name"
	extra = "" if sales else ", p.bill_no as original_no"
	rows = _sql(f"""
		select {gstin} as gstin, {party} as party_name, p.place_of_supply,
		       p.name as invoice, p.posting_date, p.base_grand_total as invoice_value,
		       (ifnull(i.igst_rate, 0) + ifnull(i.cgst_rate, 0) + ifnull(i.sgst_rate, 0)) as tax_rate,
		       sum(i.taxable_value) as taxable_value, sum(i.cgst_amount) as cgst,
		       sum(i.sgst_amount) as sgst, sum(i.igst_amount) as igst,
		       sum(i.cess_amount) as cess {extra}
		from `tab{doctype}` p join `tab{doctype} Item` i on i.parent = p.name
		where p.docstatus = 1 and p.is_return = {1 if returns else 0} {{conditions}}
		group by p.name, tax_rate
		order by p.posting_date, p.name""", filters, "p", date_field="p.posting_date")
	for row in rows:
		row.state_code, row.state_name = _state(row.place_of_supply)
		row.total_tax = flt(row.cgst) + flt(row.sgst) + flt(row.igst) + flt(row.cess)
	return rows


def gstr1(filters):
	kind = filters.get("document") or "Sales"
	if kind.startswith("Purchase"):
		rows = _gst_invoices(filters, "Purchase Invoice", returns=True)
	else:
		rows = _gst_invoices(filters, "Sales Invoice", returns=kind != "Sales")
	rows = _total(rows, "party_name", ["taxable_value", "cgst", "sgst", "igst", "cess", "total_tax"])
	return GST_INVOICE_COLUMNS, rows


def gstr2(filters):
	rows = _gst_invoices(filters, "Purchase Invoice",
	                     returns=(filters.get("document") or "Purchase") != "Purchase")
	columns = list(GST_INVOICE_COLUMNS)
	columns.insert(5, col("Original No", "original_no", "Data", 130))
	rows = _total(rows, "party_name", ["taxable_value", "cgst", "sgst", "igst", "cess", "total_tax"])
	return columns, rows


def gstr3b(filters):
	"""Table 3.1 and the input credit line — the figures the return is filed from."""
	def side(doctype, where):
		return _sql(f"""
			select ifnull(sum(i.taxable_value), 0) as taxable, ifnull(sum(i.igst_amount), 0) as igst,
			       ifnull(sum(i.cgst_amount), 0) as cgst, ifnull(sum(i.sgst_amount), 0) as sgst,
			       ifnull(sum(i.cess_amount), 0) as cess
			from `tab{doctype}` p join `tab{doctype} Item` i on i.parent = p.name
			where p.docstatus = 1 and {where} {{conditions}}""",
			filters, "p", date_field="p.posting_date")[0]

	taxed = "(ifnull(i.igst_amount, 0) + ifnull(i.cgst_amount, 0) + ifnull(i.sgst_amount, 0)) != 0"
	rcm = "ifnull(p.is_reverse_charge, 0) = 1" \
		if frappe.db.has_column("Purchase Invoice", "is_reverse_charge") else "1 = 0"
	lines = [
		("3.1 (a) Outward taxable supplies (other than zero rated, nil rated and exempted)",
		 side("Sales Invoice", taxed)),
		("3.1 (c) Other outward supplies (nil rated, exempted)",
		 side("Sales Invoice", f"not {taxed}")),
		("3.1 (d) Inward supplies (liable to reverse charge)", side("Purchase Invoice", rcm)),
		("4 (A) Eligible ITC — all other ITC", side("Purchase Invoice", f"{taxed} and not ({rcm})")),
	]
	columns = [
		col("Nature of Supplies", "nature", "Data", 430),
		col("Total Taxable Value", "taxable", "Currency", 150),
		col("Integrated Tax", "igst", "Currency", 130),
		col("Central Tax", "cgst", "Currency", 130),
		col("State/UT Tax", "sgst", "Currency", 130),
		col("Cess", "cess", "Currency", 100),
	]
	return columns, [dict(row, nature=label) for label, row in lines]


def _gst_lines(filters, doctype):
	sales = doctype == "Sales Invoice"
	gstin = "p.billing_address_gstin" if sales else "p.supplier_gstin"
	party = "p.customer_name" if sales else "p.supplier_name"
	extra = "" if sales else "p.bill_no as original_no,"
	return _sql(f"""
		select p.posting_date, p.name as invoice, {extra} {gstin} as gstin,
		       {party} as party_name, i.item_name, i.gst_hsn_code as hsn, i.qty,
		       i.rate, i.sgst_amount as sgst, i.cgst_amount as cgst, i.igst_amount as igst,
		       (ifnull(i.taxable_value, 0) + ifnull(i.sgst_amount, 0) + ifnull(i.cgst_amount, 0)
		        + ifnull(i.igst_amount, 0) + ifnull(i.cess_amount, 0)) as amount
		from `tab{doctype}` p join `tab{doctype} Item` i on i.parent = p.name
		where p.docstatus = 1 {{conditions}}
		order by p.posting_date, p.name, i.idx""", filters, "p", date_field="p.posting_date")


def _hsn_columns(original=False):
	columns = [
		col("Date", "posting_date", "Date", 100),
		col("Invoice No", "invoice", "Data", 150),
		col("Party GSTIN", "gstin", "Data", 150),
		col("Party Name", "party_name", "Data", 170),
		col("Item Name", "item_name", "Data", 220),
		col("HSN Code", "hsn", "Data", 100),
		col("Qty", "qty", "Float", 70),
		col("Price/Unit", "rate", "Currency", 110),
		col("SGST", "sgst", "Currency", 90),
		col("CGST", "cgst", "Currency", 90),
		col("IGST", "igst", "Currency", 90),
		col("Amount", "amount", "Currency", 120),
	]
	if original:
		columns.insert(2, col("Original Inv No", "original_no", "Data", 130))
	return columns


def gst_sales_hsn(filters):
	rows = _gst_lines(filters, "Sales Invoice")
	return _hsn_columns(), _total(rows, "party_name", ["qty", "sgst", "cgst", "igst", "amount"])


def gst_purchase_hsn(filters):
	rows = _gst_lines(filters, "Purchase Invoice")
	return _hsn_columns(True), _total(rows, "party_name", ["qty", "sgst", "cgst", "igst", "amount"])


def hsn_sales_summary(filters):
	rows = _sql("""
		select i.gst_hsn_code as hsn, i.item_name, sum(i.qty) as qty,
		       sum(ifnull(i.taxable_value, 0) + ifnull(i.igst_amount, 0) + ifnull(i.cgst_amount, 0)
		           + ifnull(i.sgst_amount, 0) + ifnull(i.cess_amount, 0)) as total_value,
		       sum(i.taxable_value) as taxable_value, sum(i.igst_amount) as igst,
		       sum(i.cgst_amount) as cgst, sum(i.sgst_amount) as sgst, sum(i.cess_amount) as cess
		from `tabSales Invoice` p join `tabSales Invoice Item` i on i.parent = p.name
		where p.docstatus = 1 {conditions}
		group by i.gst_hsn_code, i.item_name
		order by i.gst_hsn_code, i.item_name""", filters, "p", date_field="p.posting_date")
	for row in rows:
		row.total_tax = flt(row.igst) + flt(row.cgst) + flt(row.sgst) + flt(row.cess)
	columns = [
		col("HSN", "hsn", "Data", 100), col("Item Name", "item_name", "Data", 240),
		col("Total Quantity", "qty", "Float", 110), col("Total Value", "total_value", "Currency", 130),
		col("Taxable Value", "taxable_value", "Currency", 130), col("IGST", "igst", "Currency", 100),
		col("CGST", "cgst", "Currency", 100), col("SGST", "sgst", "Currency", 100),
		col("CESS", "cess", "Currency", 90), col("Total Tax Amount", "total_tax", "Currency", 130),
	]
	return columns, _total(rows, "item_name", ["qty", "total_value", "taxable_value", "igst",
	                                           "cgst", "sgst", "cess", "total_tax"])


def _withholding(filters, doctype, word):
	"""Tax deducted or collected at source, read off the invoice's own tax rows."""
	sales = doctype == "Sales Invoice"
	taxes = "Sales Taxes and Charges" if sales else "Purchase Taxes and Charges"
	party = "p.customer_name" if sales else "p.supplier_name"
	gstin = "p.billing_address_gstin" if sales else "p.supplier_gstin"
	master, link = ("Customer", "p.customer") if sales else ("Supplier", "p.supplier")
	section = "''" if sales else "ifnull(p.tax_withholding_category, '')"
	rows = _sql(f"""
		select {party} as party_name, {gstin} as gstin,
		       (select pan from `tab{master}` m where m.name = {link}) as pan,
		       p.name as invoice, p.base_net_total as taxable, p.base_grand_total as total,
		       abs(t.base_tax_amount) as tax_amount, t.account_head as tax_name,
		       {section} as tax_section, t.rate as tax_rate
		from `tab{doctype}` p join `tab{taxes}` t on t.parent = p.name
		where p.docstatus = 1 and t.account_head like %(word)s {{conditions}}
		order by p.posting_date, p.name""",
		frappe._dict(filters, word=f"%{word}%"), "p", date_field="p.posting_date")
	columns = [
		col("Party Name", "party_name", "Data", 180), col("Party GST", "gstin", "Data", 150),
		col("Party PAN", "pan", "Data", 110), col("Invoice No", "invoice", "Data", 150),
		col("Taxable Amount", "taxable", "Currency", 130), col("Total Amount", "total", "Currency", 130),
		col(f"{word} Amount", "tax_amount", "Currency", 120), col("Tax Name", "tax_name", "Data", 180),
		col("Tax Section", "tax_section", "Data", 110), col("Tax Rate", "tax_rate", "Percent", 90),
	]
	return columns, _total(rows, "party_name", ["taxable", "total", "tax_amount"])


def tds_payable(filters):
	return _withholding(filters, "Purchase Invoice", "TDS")


def tds_receivable(filters):
	return _withholding(filters, "Sales Invoice", "TDS")


def tcs_payable(filters):
	return _withholding(filters, "Sales Invoice", "TCS")


def tcs_receivable(filters):
	return _withholding(filters, "Purchase Invoice", "TCS")


def balance_sheet(filters):
	"""Liabilities and assets as they stand on a day, by account group."""
	rows = _sql("""
		select a.root_type, a.parent_account, sum(gl.debit - gl.credit) as balance
		from `tabGL Entry` gl join `tabAccount` a on a.name = gl.account
		where gl.is_cancelled = 0 and a.root_type in ('Asset', 'Liability', 'Equity')
		  and gl.posting_date <= %(to_date)s {conditions}
		group by a.root_type, a.parent_account
		having abs(balance) > 0.005
		order by field(a.root_type, 'Liability', 'Equity', 'Asset'), a.parent_account""",
		filters, "gl")
	out, totals = [], {"Liabilities": 0.0, "Assets": 0.0}
	for row in rows:
		side = "Assets" if row.root_type == "Asset" else "Liabilities"
		amount = flt(row.balance) if side == "Assets" else -flt(row.balance)
		totals[side] += amount
		out.append({"side": side, "particulars": (row.parent_account or "").rsplit(" - ", 1)[0],
		            "amount": amount})
	# What the business has earned and not yet moved to capital sits between
	# the two sides; without it they would not agree.
	earned = totals["Assets"] - totals["Liabilities"]
	if abs(earned) > 0.005:
		out.append({"side": "Liabilities", "particulars": _("Net income (profit)"), "amount": earned})
		totals["Liabilities"] += earned
	out.sort(key=lambda r: 0 if r["side"] == "Liabilities" else 1)
	for side in ("Liabilities", "Assets"):
		out.append({"side": side, "particulars": _("Total {0}").format(side),
		            "amount": totals[side], "bold": 1})
	columns = [col("", "side", "Data", 120), col("Particulars", "particulars", "Data", 320),
	           col("Amount", "amount", "Currency", 160)]
	return columns, out


# ---------------------------------------------------------------------------
# Transaction
# ---------------------------------------------------------------------------
def bill_wise_profit(filters):
	rows = _sql("""
		select p.posting_date, p.name as invoice, p.customer_name as party_name,
		       p.base_grand_total as invoice_amount, sum(i.base_net_amount) as sales_amount,
		       sum(ifnull(i.incoming_rate, 0) * i.stock_qty) as purchase_amount
		from `tabSales Invoice` p join `tabSales Invoice Item` i on i.parent = p.name
		where p.docstatus = 1 and p.is_return = 0 {conditions}
		group by p.name
		order by p.posting_date desc, p.name desc""",
		filters, "p", date_field="p.posting_date", where=[("p.customer = %(customer)s", "customer")])
	for row in rows:
		row.profit = flt(row.sales_amount) - flt(row.purchase_amount)
	columns = [
		col("Date", "posting_date", "Date", 100), col("Invoice No.", "invoice", "Data", 150),
		col("Party Name", "party_name", "Data", 190), col("Invoice Amount", "invoice_amount", "Currency", 130),
		col("Sales Amount", "sales_amount", "Currency", 130),
		col("Purchase Amount", "purchase_amount", "Currency", 140), col("Profit", "profit", "Currency", 120),
	]
	summary = [_card(_("Net Profit"), sum(flt(r.profit) for r in rows))]
	return columns, _total(rows, "party_name", ["invoice_amount", "sales_amount",
	                                            "purchase_amount", "profit"]), None, None, summary


def cash_bank(filters):
	"""Every rupee into and out of the cash drawer and the banks, with a running balance."""
	account = filters.get("account")
	where = [("gl.owner = %(staff)s", "staff"), ("gl.account = %(account)s", "account"),
	         ("gl.voucher_type = %(voucher_type)s", "voucher_type")]
	opening = _sql("""
		select ifnull(sum(gl.debit - gl.credit), 0) as balance
		from `tabGL Entry` gl join `tabAccount` a on a.name = gl.account
		where gl.is_cancelled = 0 and a.account_type in ('Bank', 'Cash')
		  and gl.posting_date < %(from_date)s {conditions}""",
		filters, "gl", where=[("gl.account = %(account)s", "account")])[0].balance
	rows = _sql("""
		select gl.posting_date, gl.voucher_type, gl.voucher_no, gl.against as party,
		       gl.credit as paid, gl.debit as received, gl.remarks as notes, gl.owner as created_by,
		       a.account_name as account
		from `tabGL Entry` gl join `tabAccount` a on a.name = gl.account
		where gl.is_cancelled = 0 and a.account_type in ('Bank', 'Cash') {conditions}
		order by gl.posting_date, gl.creation""",
		filters, "gl", date_field="gl.posting_date", where=where)
	balance = flt(opening)
	out = [{"voucher_type": _("Opening Balance"), "balance": balance, "bold": 1}]
	for row in rows:
		balance += flt(row.received) - flt(row.paid)
		row.balance = balance
		row.voucher_type = VOUCHERS.get(row.voucher_type, row.voucher_type)
		out.append(row)
	columns = [
		col("Date", "posting_date", "Date", 100), col("Voucher Type", "voucher_type", "Data", 140),
		col("Txn No", "voucher_no", "Data", 160), col("Party", "party", "Data", 180),
		col("Account", "account", "Data", 160),
		col("Paid", "paid", "Currency", 110), col("Received", "received", "Currency", 110),
		col("Balance", "balance", "Currency", 130), col("Notes", "notes", "Data", 200),
		col("Created By", "created_by", "Data", 170),
	]
	summary = [_card(_("Received"), sum(flt(r.received) for r in rows)),
	           _card(_("Paid"), sum(flt(r.paid) for r in rows)),
	           _card(_("Closing Balance"), balance)]
	return columns, out, None, None, summary


DAYBOOK_TYPES = ["Sales Invoices", "Sales Return", "Purchase", "Purchase Return",
                 "Payment In", "Payment Out", "Expense"]


def daybook(filters):
	"""Everything that happened in the period, in the order it happened."""
	parts = []

	def add(sql, alias, date_field):
		parts.extend(_sql(sql, filters, alias, date_field=date_field,
		                  where=[(f"{alias}.owner = %(staff)s", "staff")]))

	add("""select p.posting_date, p.creation, p.customer_name as party_name,
	              if(p.is_return = 1, 'Sales Return', 'Sales Invoices') as txn_type, p.name as txn_no,
	              p.base_grand_total as total,
	              greatest(p.base_grand_total - p.outstanding_amount, 0) as money_in,
	              greatest(p.outstanding_amount - p.base_grand_total, 0)
	                + if(p.is_return = 1, abs(p.base_paid_amount), 0) as money_out,
	              p.owner as created_by
	       from `tabSales Invoice` p where p.docstatus = 1 {conditions}""", "p", "p.posting_date")
	add("""select p.posting_date, p.creation, p.supplier_name as party_name,
	              if(p.is_return = 1, 'Purchase Return', 'Purchase') as txn_type, p.name as txn_no,
	              p.base_grand_total as total, 0 as money_in, 0 as money_out, p.owner as created_by
	       from `tabPurchase Invoice` p where p.docstatus = 1 {conditions}""", "p", "p.posting_date")
	add("""select p.posting_date, p.creation, p.party_name,
	              if(p.payment_type = 'Receive', 'Payment In', 'Payment Out') as txn_type,
	              p.name as txn_no, p.paid_amount as total,
	              if(p.payment_type = 'Receive', p.paid_amount, 0) as money_in,
	              if(p.payment_type = 'Pay', p.paid_amount, 0) as money_out, p.owner as created_by
	       from `tabPayment Entry` p
	       where p.docstatus = 1 and p.payment_type in ('Receive', 'Pay') {conditions}""",
	    "p", "p.posting_date")
	add("""select p.posting_date, p.creation, ifnull(p.supplier, '') as party_name,
	              'Expense' as txn_type, p.name as txn_no, p.grand_total as total,
	              0 as money_in, p.paid_amount as money_out, p.owner as created_by
	       from `tabBranch Expense` p where p.docstatus = 1 {conditions}""", "p", "p.posting_date")

	wanted = filters.get("transaction_type")
	rows = sorted((r for r in parts if not wanted or r.txn_type == wanted),
	              key=lambda r: (r.posting_date, r.creation))
	balance = 0.0
	for row in rows:
		balance += flt(row.money_in) - flt(row.money_out)
		row.balance = balance
	columns = [
		col("Date", "posting_date", "Date", 100), col("Party Name", "party_name", "Data", 190),
		col("Transaction Type", "txn_type", "Data", 140), col("Transaction No.", "txn_no", "Data", 160),
		col("Total Amount", "total", "Currency", 130), col("Money In", "money_in", "Currency", 120),
		col("Money Out", "money_out", "Currency", 120), col("Balance Amount", "balance", "Currency", 130),
		col("Created By", "created_by", "Data", 180),
	]
	summary = [_card(_("Net Amount"), balance)]
	return columns, _total(rows, "party_name", ["total", "money_in", "money_out"]), None, None, summary


def expense_category(filters):
	rows = _sql("""
		select (select a.account_name from `tabAccount` a where a.name = p.category) as category,
		       sum(p.grand_total) as total
		from `tabBranch Expense` p
		where p.docstatus = 1 {conditions}
		group by p.category order by total desc""", filters, "p", date_field="p.posting_date")
	columns = [col("Category", "category", "Data", 280), col("Total Amount", "total", "Currency", 150)]
	return columns, _total(rows, "category", ["total"])


def expense_transactions(filters):
	rows = _sql("""
		select p.posting_date, p.name as expense_no,
		       (select a.account_name from `tabAccount` a where a.name = p.category) as category,
		       p.mode_of_payment, p.grand_total as total
		from `tabBranch Expense` p
		where p.docstatus = 1 {conditions}
		order by p.posting_date desc, p.name desc""",
		filters, "p", date_field="p.posting_date", where=[("p.category = %(category)s", "category")])
	columns = [
		col("Date", "posting_date", "Date", 100), col("Expense Number", "expense_no", "Data", 160),
		col("Category", "category", "Data", 240), col("Payment Mode", "mode_of_payment", "Data", 140),
		col("Total Amount", "total", "Currency", 140),
	]
	return columns, _total(rows, "category", ["total"])


def profit_and_loss(filters):
	rows = _sql("""
		select a.root_type, a.account_name, sum(gl.credit - gl.debit) as amount
		from `tabGL Entry` gl join `tabAccount` a on a.name = gl.account
		where gl.is_cancelled = 0 and a.root_type in ('Income', 'Expense')
		  and gl.voucher_type != 'Period Closing Voucher' {conditions}
		group by a.root_type, a.name
		having abs(amount) > 0.005
		order by field(a.root_type, 'Income', 'Expense'), a.account_name""",
		filters, "gl", date_field="gl.posting_date")
	out, income, expense = [], 0.0, 0.0
	for kind, label in (("Income", _("Income")), ("Expense", _("Expenses"))):
		out.append({"particulars": label, "bold": 1})
		for row in (r for r in rows if r.root_type == kind):
			amount = flt(row.amount) if kind == "Income" else -flt(row.amount)
			out.append({"particulars": "    " + row.account_name, "amount": amount})
			if kind == "Income":
				income += amount
			else:
				expense += amount
		out.append({"particulars": _("Total {0}").format(label),
		            "amount": income if kind == "Income" else expense, "bold": 1})
	out.append({"particulars": _("Net Profit"), "amount": income - expense, "bold": 1})
	columns = [col("Particulars", "particulars", "Data", 380), col("Amount", "amount", "Currency", 170)]
	summary = [_card(_("Income"), income), _card(_("Expenses"), expense),
	           _card(_("Net Profit"), income - expense)]
	return columns, out, None, None, summary


def purchase_summary(filters):
	rows = _sql("""
		select p.name as purchase_no, p.bill_no as original_no, p.posting_date,
		       p.supplier_name as party_name, p.base_grand_total as amount, p.remarks as notes
		from `tabPurchase Invoice` p
		where p.docstatus = 1 and p.is_return = 0 {conditions}
		order by p.posting_date desc, p.name desc""",
		filters, "p", date_field="p.posting_date", where=[("p.supplier = %(supplier)s", "supplier")])
	columns = [
		col("Purchase No", "purchase_no", "Data", 150),
		col("Original Invoice No", "original_no", "Data", 150),
		col("Purchase Date", "posting_date", "Date", 110), col("Party Name", "party_name", "Data", 200),
		col("Purchase Amount", "amount", "Currency", 140), col("Notes", "notes", "Data", 220),
	]
	summary = [_card(_("Total Purchases"), sum(flt(r.amount) for r in rows))]
	return columns, _total(rows, "party_name", ["amount"]), None, None, summary


SALES_COLUMNS = [
	col("Date", "posting_date", "Date", 100), col("Invoice No", "invoice", "Data", 150),
	col("Party Name", "party_name", "Data", 190), col("Created By", "created_by", "Data", 180),
	col("Due Date", "due_date", "Date", 100), col("Amount", "amount", "Currency", 120),
	col("Balance Amount", "balance", "Currency", 130), col("Invoice Type", "invoice_type", "Data", 110),
	col("Invoice Status", "status", "Data", 110),
]


def _sales_summary(filters, where):
	rows = _sql("""
		select p.posting_date, p.name as invoice, p.customer_name as party_name, p.owner as created_by,
		       p.due_date, p.base_grand_total as amount, p.outstanding_amount as balance,
		       ifnull((select lower(sp.mode_of_payment) from `tabSales Invoice Payment` sp
		               where sp.parent = p.name order by sp.idx limit 1), 'credit') as invoice_type,
		       p.status,
		       (select st.sales_person from `tabSales Team` st
		        where st.parent = p.name and st.parenttype = 'Sales Invoice'
		        order by st.idx limit 1) as sales_person
		from `tabSales Invoice` p
		where p.docstatus = 1 and p.is_return = 0 {conditions}
		order by p.posting_date desc, p.name desc""",
		filters, "p", date_field="p.posting_date", where=where)
	summary = [_card(_("Total Sales"), sum(flt(r.amount) for r in rows)),
	           _card(_("Balance"), sum(flt(r.balance) for r in rows)),
	           _card(_("Invoices"), len(rows), "Int")]
	return _total(rows, "party_name", ["amount", "balance"]), summary


def sales_summary_staff(filters):
	rows, summary = _sales_summary(filters, [
		("p.owner = %(staff)s", "staff"),
		("exists (select 1 from `tabSales Team` st where st.parent = p.name"
		 " and st.sales_person = %(sales_person)s)", "sales_person"),
	])
	columns = list(SALES_COLUMNS)
	columns.insert(4, col("Sold By", "sales_person", "Data", 150))
	return columns, rows, None, None, summary


def sales_summary_category(filters):
	rows, summary = _sales_summary(filters, [
		("p.customer_group = %(customer_group)s", "customer_group")])
	return SALES_COLUMNS, rows, None, None, summary


# ---------------------------------------------------------------------------
# Item
# ---------------------------------------------------------------------------
def _stock(filters, group_by_warehouse=False):
	"""Stock on hand with what it cost and what it sells for."""
	extra = ", w.warehouse_name as godown" if group_by_warehouse else ""
	group = "b.item_code, b.warehouse" if group_by_warehouse else "b.item_code"
	return _sql(f"""
		select i.item_name, i.name as item_code, i.item_group,
		       (select ip.price_list_rate from `tabItem Price` ip
		        where ip.item_code = i.name and ip.buying = 1
		        order by ip.modified desc limit 1) as purchase_price,
		       (select ip.price_list_rate from `tabItem Price` ip
		        where ip.item_code = i.name and ip.selling = 1
		        order by ip.modified desc limit 1) as selling_price,
		       sum(b.actual_qty) as qty, sum(b.stock_value) as stock_value {extra}
		from `tabBin` b join `tabItem` i on i.name = b.item_code
		join `tabWarehouse` w on w.name = b.warehouse
		where i.disabled = 0 {{conditions}}
		group by {group}
		order by i.item_name""",
		filters, "w", branch_field="custom_branch",
		where=[("i.item_group = %(item_group)s", "item_group"),
		       ("b.warehouse = %(warehouse)s", "warehouse"),
		       ("i.name = %(item_code)s", "item_code")])


STOCK_COLUMNS = [
	col("Item Name", "item_name", "Data", 260), col("Item Code", "item_code", "Data", 170),
	col("Purchase Price", "purchase_price", "Currency", 120),
	col("Selling Price", "selling_price", "Currency", 120),
	col("Stock Quantity", "qty", "Float", 120), col("Stock Value", "stock_value", "Currency", 140),
]


def _stock_cards(rows):
	return [_card(_("Total Stock Value"), sum(flt(r.stock_value) for r in rows)),
	        _card(_("Total Stock Quantity"), sum(flt(r.qty) for r in rows), "Float")]


def stock_summary(filters):
	rows = _stock(filters)
	columns = list(STOCK_COLUMNS)
	columns.insert(1, col("Category", "item_group", "Data", 140))
	return columns, _total(rows, "item_name", ["qty", "stock_value"]), None, None, _stock_cards(rows)


def stock_summary_godown(filters):
	rows = _stock(filters, group_by_warehouse=True)
	columns = list(STOCK_COLUMNS)
	columns.insert(0, col("Godown", "godown", "Data", 200))
	return columns, _total(rows, "item_name", ["qty", "stock_value"]), None, None, _stock_cards(rows)


def low_stock(filters):
	rows = _stock(filters)
	levels = dict(frappe.db.sql("""select parent, max(warehouse_reorder_level)
	                               from `tabItem Reorder` group by parent"""))
	out = []
	for row in rows:
		row.low_level = flt(levels.get(row.item_code)) or LOW_STOCK_AT
		if flt(row.qty) <= row.low_level:
			out.append(row)
	columns = [
		col("Item Name", "item_name", "Data", 260), col("Item Code", "item_code", "Data", 170),
		col("Stock Quantity", "qty", "Float", 120), col("Low Stock Level", "low_level", "Float", 120),
		col("Stock Value", "stock_value", "Currency", 140),
	]
	return columns, out, None, None, [_card(_("Total Stock Value"),
	                                        sum(flt(r.stock_value) for r in out))]


def rate_list(filters):
	conditions, values = "", {}
	if filters.get("item_group"):
		conditions, values = " and i.item_group = %(item_group)s", {"item_group": filters.item_group}
	rows = frappe.db.sql(f"""
		select i.item_name, i.name as item_code, i.item_group,
		       ifnull((select ip.price_list_rate from `tabItem Price` ip
		               where ip.item_code = i.name and ip.price_list = 'MRP' limit 1),
		              (select ip.price_list_rate from `tabItem Price` ip
		               where ip.item_code = i.name and ip.selling = 1
		               order by ip.modified desc limit 1)) as mrp,
		       (select ip.price_list_rate from `tabItem Price` ip
		        where ip.item_code = i.name and ip.selling = 1
		        order by ip.modified desc limit 1) as selling_price
		from `tabItem` i
		where i.disabled = 0 and ifnull(i.is_sales_item, 1) = 1 {conditions}
		order by i.item_name""", values, as_dict=True)
	columns = [
		col("Name", "item_name", "Data", 280), col("Item Code", "item_code", "Data", 180),
		col("Category", "item_group", "Data", 140),
		col("MRP", "mrp", "Currency", 120), col("Selling Price", "selling_price", "Currency", 130),
	]
	return columns, rows


def stock_detail(filters):
	if not filters.get("item_code"):
		frappe.throw(_("Choose the item whose stock movement you want to see."), title=_("Item"))
	rows = _sql("""
		select s.posting_date, s.voucher_type, s.voucher_no, w.warehouse_name as godown,
		       s.actual_qty as qty, s.qty_after_transaction as closing
		from `tabStock Ledger Entry` s join `tabWarehouse` w on w.name = s.warehouse
		where s.is_cancelled = 0 and s.item_code = %(item_code)s {conditions}
		order by s.posting_date, s.posting_time, s.creation""",
		filters, "w", branch_field="custom_branch", date_field="s.posting_date")
	for row in rows:
		row.notes = row.voucher_no
		row.voucher_type = VOUCHERS.get(row.voucher_type, row.voucher_type)
	columns = [
		col("Date", "posting_date", "Date", 100), col("Transaction Type", "voucher_type", "Data", 160),
		col("Godown", "godown", "Data", 200), col("Qty", "qty", "Float", 90),
		col("Closing Stock", "closing", "Float", 120), col("Notes", "notes", "Data", 180),
	]
	return columns, rows


def _item_flow(filters, group, where):
	"""Sold and bought, side by side, grouped by item or by party."""
	out = {}
	for doctype, party, key in (("Sales Invoice", "p.customer_name", "sales"),
	                            ("Purchase Invoice", "p.supplier_name", "purchase")):
		select = {"item": "i.item_code as k, i.item_name as label",
		          "party": f"{party} as k, {party} as label"}[group]
		rows = _sql(f"""
			select {select}, sum(i.qty) as qty, sum(i.base_net_amount) as amount
			from `tab{doctype}` p join `tab{doctype} Item` i on i.parent = p.name
			where p.docstatus = 1 {{conditions}}
			group by k""", filters, "p", date_field="p.posting_date",
			where=[(clause.replace("{party}", party), name) for clause, name in where])
		for row in rows:
			line = out.setdefault(row.k, frappe._dict(
				key=row.k, label=row.label, sales_qty=0, sales_amount=0,
				purchase_qty=0, purchase_amount=0))
			line[f"{key}_qty"] = flt(row.qty)
			line[f"{key}_amount"] = flt(row.amount)
	return sorted(out.values(), key=lambda r: (r.label or "").lower())


FLOW_NUMBERS = ["sales_qty", "sales_amount", "purchase_qty", "purchase_amount"]


def item_report_by_party(filters):
	rows = _item_flow(filters, "item", [("i.item_group = %(item_group)s", "item_group"),
	                                    ("{party} like concat('%%', %(party)s, '%%')", "party")])
	columns = [
		col("Item Name", "label", "Data", 280), col("Item Code", "key", "Data", 180),
		col("Sales Quantity", "sales_qty", "Float", 120), col("Sales Amount", "sales_amount", "Currency", 130),
		col("Purchase Quantity", "purchase_qty", "Float", 130),
		col("Purchase Amount", "purchase_amount", "Currency", 140),
	]
	return columns, _total(rows, "label", FLOW_NUMBERS)


def item_sales_purchase(filters):
	rows = _item_flow(filters, "item", [("i.item_group = %(item_group)s", "item_group")])
	columns = [
		col("Item Name", "label", "Data", 300), col("Sales Quantity", "sales_qty", "Float", 130),
		col("Purchase Quantity", "purchase_qty", "Float", 140),
	]
	return columns, _total(rows, "label", ["sales_qty", "purchase_qty"])


def party_report_by_item(filters):
	rows = _item_flow(filters, "party", [("i.item_code = %(item_code)s", "item_code")])
	columns = [
		col("Party Name", "label", "Data", 280),
		col("Sales Quantity", "sales_qty", "Float", 120), col("Sales Amount", "sales_amount", "Currency", 130),
		col("Purchase Quantity", "purchase_qty", "Float", 130),
		col("Purchase Amount", "purchase_amount", "Currency", 140),
	]
	return columns, _total(rows, "label", FLOW_NUMBERS)


def item_batch(filters):
	conditions, values = "", {}
	if cint(filters.get("hide_out_of_stock")):
		conditions += " and ifnull(b.batch_qty, 0) > 0"
	if cint(filters.get("expiring_in_days")):
		conditions += " and b.expiry_date is not null and b.expiry_date <= %(by)s"
		values["by"] = add_days(nowdate(), cint(filters.expiring_in_days))
	rows = frappe.db.sql(f"""
		select i.item_name, b.name as batch_no, b.expiry_date, b.manufacturing_date,
		       (select ip.price_list_rate from `tabItem Price` ip
		        where ip.item_code = i.name and ip.selling = 1
		        order by ip.modified desc limit 1) as mrp,
		       (select ip.price_list_rate from `tabItem Price` ip
		        where ip.item_code = i.name and ip.buying = 1
		        order by ip.modified desc limit 1) as purchase_price,
		       (select ip.price_list_rate from `tabItem Price` ip
		        where ip.item_code = i.name and ip.selling = 1
		        order by ip.modified desc limit 1) as selling_price,
		       b.batch_qty as qty
		from `tabBatch` b join `tabItem` i on i.name = b.item
		where b.disabled = 0 {conditions}
		order by i.item_name, b.expiry_date""", values, as_dict=True)
	columns = [
		col("Item Name", "item_name", "Data", 260), col("Batch Number", "batch_no", "Data", 150),
		col("Expiry Date", "expiry_date", "Date", 110),
		col("Manufacturing Date", "manufacturing_date", "Date", 140),
		col("MRP", "mrp", "Currency", 110), col("Purchase Price", "purchase_price", "Currency", 120),
		col("Selling Price", "selling_price", "Currency", 120), col("Current Stock", "qty", "Float", 120),
	]
	return columns, rows


def serial_items(filters):
	rows = _sql("""
		select i.item_name, s.item_code, s.name as serial_no,
		       ifnull(nullif(s.a3_imei_1, ''), s.name) as imei, s.status,
		       w.warehouse_name as godown, date(s.creation) as received_on
		from `tabSerial No` s join `tabItem` i on i.name = s.item_code
		left join `tabWarehouse` w on w.name = s.warehouse
		where 1 = 1 {conditions}
		order by i.item_name, s.name""",
		filters, "s", branch_field="a3_branch",
		where=[("s.item_code = %(item_code)s", "item_code"), ("s.status = %(status)s", "status"),
		       ("i.item_group = %(item_group)s", "item_group")])
	columns = [
		col("Item Name", "item_name", "Data", 260), col("Item Code", "item_code", "Data", 170),
		col("Serial / IMEI", "imei", "Data", 170), col("Status", "status", "Data", 100),
		col("Godown", "godown", "Data", 200), col("Received On", "received_on", "Date", 110),
	]
	return columns, rows, None, None, [_card(_("Pieces"), len(rows), "Int")]


# ---------------------------------------------------------------------------
# Party
# ---------------------------------------------------------------------------
def receivable_ageing(filters):
	today = getdate(filters.get("to_date") or nowdate())
	rows = _sql("""
		select p.customer_name as party_name, p.due_date, p.outstanding_amount as due
		from `tabSales Invoice` p
		where p.docstatus = 1 and p.outstanding_amount > 0.005 {conditions}""",
		filters, "p", where=[("p.customer_name like concat('%%', %(party)s, '%%')", "party")])
	buckets = ["by_tomorrow", "upcoming", "total_due", "d1_15", "d16_30", "d30", "total_overdue", "total"]
	out = {}
	for row in rows:
		line = out.setdefault(row.party_name, frappe._dict(
			party_name=row.party_name, **{bucket: 0.0 for bucket in buckets}))
		late = (today - getdate(row.due_date or today)).days
		if late <= 0:
			line["by_tomorrow" if late >= -1 else "upcoming"] += flt(row.due)
			line.total_due += flt(row.due)
		else:
			line["d1_15" if late <= 15 else "d16_30" if late <= 30 else "d30"] += flt(row.due)
			line.total_overdue += flt(row.due)
		line.total += flt(row.due)
	data = sorted(out.values(), key=lambda r: -r.total)
	columns = [
		col("Party Name", "party_name", "Data", 220),
		col("Not yet due: By Tomorrow", "by_tomorrow", "Currency", 150),
		col("Not yet due: Upcoming", "upcoming", "Currency", 150),
		col("T. Due", "total_due", "Currency", 120),
		col("Overdue: 1-15 Days", "d1_15", "Currency", 140),
		col("Overdue: 16-30 Days", "d16_30", "Currency", 140),
		col("Overdue: 30+ Days", "d30", "Currency", 140),
		col("T. Overdue", "total_overdue", "Currency", 130), col("T. Amount", "total", "Currency", 130),
	]
	return columns, _total(data, "party_name", buckets)


def _party_type(filters):
	return "Supplier" if (filters.get("party_type") or "Customer") == "Supplier" else "Customer"


def party_ledger(filters):
	if not filters.get("party"):
		frappe.throw(_("Choose the party whose statement you want to see."), title=_("Party"))
	party_type = _party_type(filters)
	values = frappe._dict(filters, party_type=party_type)
	opening = _sql("""
		select ifnull(sum(gl.debit - gl.credit), 0) as balance from `tabGL Entry` gl
		where gl.is_cancelled = 0 and gl.party_type = %(party_type)s and gl.party = %(party)s
		  and gl.posting_date < %(from_date)s {conditions}""", values, "gl")[0].balance
	rows = _sql("""
		select gl.posting_date, gl.voucher_type, gl.voucher_no, gl.debit, gl.credit, gl.remarks as notes
		from `tabGL Entry` gl
		where gl.is_cancelled = 0 and gl.party_type = %(party_type)s and gl.party = %(party)s
		  {conditions}
		order by gl.posting_date, gl.creation""", values, "gl", date_field="gl.posting_date")
	balance = flt(opening)
	out = [{"voucher_type": _("Opening Balance"), "balance": balance, "bold": 1}]
	for row in rows:
		balance += flt(row.debit) - flt(row.credit)
		row.balance = balance
		row.voucher_type = VOUCHERS.get(row.voucher_type, row.voucher_type)
		out.append(row)
	out.append({"voucher_type": _("Closing Balance"), "balance": balance, "bold": 1,
	            "debit": sum(flt(r.debit) for r in rows), "credit": sum(flt(r.credit) for r in rows)})
	columns = [
		col("Date", "posting_date", "Date", 100), col("Voucher", "voucher_type", "Data", 150),
		col("Txn No", "voucher_no", "Data", 170), col("Debit", "debit", "Currency", 120),
		col("Credit", "credit", "Currency", 120), col("Balance", "balance", "Currency", 130),
		col("Notes", "notes", "Data", 240),
	]
	billed = sum(flt(r.debit if party_type == "Customer" else r.credit) for r in rows)
	settled = sum(flt(r.credit if party_type == "Customer" else r.debit) for r in rows)
	summary = [
		_card(_("Total Receivable Amount") if party_type == "Customer" else _("Total Payable Amount"),
		      balance if party_type == "Customer" else -balance),
		_card(_("Total Sales Amount") if party_type == "Customer" else _("Total Purchase Amount"), billed),
		_card(_("Total Received Amount") if party_type == "Customer" else _("Total Paid Amount"), settled),
	]
	return columns, out, None, None, summary


def party_outstanding(filters):
	"""What every customer owes the shop and the shop owes every supplier."""
	rows = _sql("""
		select gl.party_type, gl.party, sum(gl.debit - gl.credit) as balance
		from `tabGL Entry` gl
		where gl.is_cancelled = 0 and gl.party_type in ('Customer', 'Supplier')
		  and ifnull(gl.party, '') != '' and gl.posting_date <= %(to_date)s {conditions}
		group by gl.party_type, gl.party
		having abs(balance) > 0.005""", filters, "gl")
	customers = {r.name: r for r in frappe.get_all(
		"Customer", fields=["name", "customer_name", "customer_group", "mobile_no"],
		filters={"name": ["in", [r.party for r in rows if r.party_type == "Customer"] or [""]]})}
	suppliers = {r.name: r for r in frappe.get_all(
		"Supplier", fields=["name", "supplier_name", "supplier_group", "mobile_no"],
		filters={"name": ["in", [r.party for r in rows if r.party_type == "Supplier"] or [""]]})}
	show = filters.get("show") or "All"
	wanted_group = filters.get("customer_group")
	out = []
	for row in rows:
		master = (customers if row.party_type == "Customer" else suppliers).get(row.party) or {}
		balance = flt(row.balance)
		if show == "To Collect" and balance <= 0:
			continue
		if show == "To Pay" and balance >= 0:
			continue
		category = master.get("customer_group") or master.get("supplier_group") or ""
		if wanted_group and category != wanted_group:
			continue
		out.append({
			"party_name": master.get("customer_name") or master.get("supplier_name") or row.party,
			"category": category, "contact": master.get("mobile_no") or "",
			"balance": abs(balance), "direction": _("To Collect") if balance > 0 else _("To Pay"),
		})
	out.sort(key=lambda r: (r["party_name"] or "").lower())
	columns = [
		col("Name", "party_name", "Data", 240), col("Category", "category", "Data", 150),
		col("Contact Number", "contact", "Data", 140),
		col("Closing Balance", "balance", "Currency", 150), col("", "direction", "Data", 100),
	]
	summary = [
		_card(_("To Collect"), sum(r["balance"] for r in out if r["direction"] == _("To Collect"))),
		_card(_("To Pay"), sum(r["balance"] for r in out if r["direction"] == _("To Pay"))),
	]
	return columns, out, None, None, summary


# ---------------------------------------------------------------------------
# The table everything else is written from
# ---------------------------------------------------------------------------
def _report(section, fn, description, filters, roles=SHOP, ref="Sales Invoice"):
	return {"section": section, "run": fn, "description": description,
	        "filters": filters, "roles": roles, "ref_doctype": ref}


DOC_SALES = f("document", "Show", "Select", "Sales\nSales Return/ Credit Note\nPurchase Return/ Debit Note",
              default="Sales")
DOC_PURCHASE = f("document", "Show", "Select", "Purchase\nPurchase Return", default="Purchase")

REPORTS = {
	# ---- GST
	"Balance Sheet Summary": _report("gst", balance_sheet,
		"Liabilities and assets as they stand on a day.", [AS_ON, BRANCH], OFFICE, "GL Entry"),
	"GSTR-1 (Sales)": _report("gst", gstr1,
		"Outward supplies, invoice by invoice, the way GSTR-1 asks for them.",
		[FROM, TO, DOC_SALES, BRANCH], OFFICE),
	"GSTR-2 (Purchase)": _report("gst", gstr2,
		"Inward supplies, bill by bill, with the supplier's own number.",
		[FROM, TO, DOC_PURCHASE, BRANCH], OFFICE, "Purchase Invoice"),
	"GSTR-3b": _report("gst", gstr3b,
		"The summary figures GSTR-3B is filed from.", PERIOD, OFFICE),
	"GST Purchase (With HSN)": _report("gst", gst_purchase_hsn,
		"Every purchased line with its HSN code and tax.", PERIOD, OFFICE, "Purchase Invoice"),
	"GST Sales (With HSN)": _report("gst", gst_sales_hsn,
		"Every sold line with its HSN code and tax.", PERIOD, OFFICE),
	"HSN Wise Sales Summary": _report("gst", hsn_sales_summary,
		"Sales added up by HSN code.", PERIOD, OFFICE),
	"TDS Payable": _report("gst", tds_payable,
		"Tax deducted from suppliers' bills, owed to the government.", PERIOD, OFFICE, "Purchase Invoice"),
	"TDS Receivable": _report("gst", tds_receivable,
		"Tax customers deducted from the shop's bills.", PERIOD, OFFICE),
	"TCS Payable": _report("gst", tcs_payable,
		"Tax collected from customers, owed to the government.", PERIOD, OFFICE),
	"TCS Receivable": _report("gst", tcs_receivable,
		"Tax suppliers collected on the shop's purchases.", PERIOD, OFFICE, "Purchase Invoice"),
	# ---- Transaction
	"Bill Wise Profit": _report("transaction", bill_wise_profit,
		"What each bill sold for, what the goods cost, and what was left.",
		[FROM, TO, CUSTOMER, BRANCH], OFFICE),
	"Cash and Bank Report (All Payments)": _report("transaction", cash_bank,
		"Every rupee into and out of the cash drawer and the banks.",
		[FROM, TO, STAFF, f("account", "Bank Account", "Link", "Account"),
		 f("voucher_type", "Transaction Type", "Select",
		   "Sales Invoice\nPurchase Invoice\nPayment Entry\nJournal Entry"), BRANCH],
		OFFICE, "GL Entry"),
	"Daybook - Staff Wise": _report("transaction", daybook,
		"Everything that happened in the period, in the order it happened.",
		[FROM, TO, STAFF, f("transaction_type", "Transaction Type", "Select",
		                    "\n".join(DAYBOOK_TYPES)), BRANCH]),
	"Expense Category Report": _report("transaction", expense_category,
		"What was spent, added up by kind of expense.", PERIOD, SHOP, "Branch Expense"),
	"Expense Transaction Report": _report("transaction", expense_transactions,
		"Every expense in the period, one by one.",
		[FROM, TO, f("category", "Expense Category", "Link", "Account"), BRANCH],
		SHOP, "Branch Expense"),
	"Profit And Loss Report": _report("transaction", profit_and_loss,
		"Income, expenses and what was left for the period.", PERIOD, OFFICE, "GL Entry"),
	"Purchase Summary": _report("transaction", purchase_summary,
		"Every purchase bill in the period.", [FROM, TO, SUPPLIER, BRANCH], SHOP, "Purchase Invoice"),
	"Sales Summary - Staff Wise": _report("transaction", sales_summary_staff,
		"Every sale in the period, with who billed it and who sold it.",
		[FROM, TO, STAFF, f("sales_person", "Sold By", "Link", "Sales Person"), BRANCH]),
	# ---- Item
	"Item Batch Report": _report("item", item_batch,
		"Batches on hand with their expiry and prices.",
		[f("hide_out_of_stock", "Hide out of stock batches", "Check"),
		 f("expiring_in_days", "Items expiring in (days)", "Int")], SHOP, "Item"),
	"Item Report By Party": _report("item", item_report_by_party,
		"What was sold and bought of each item, for one party or all.",
		[FROM, TO, ITEM_GROUP, PARTY, BRANCH]),
	"Serial Items Report": _report("item", serial_items,
		"Every serialised piece, by IMEI, and where it is now.",
		[ITEM, ITEM_GROUP, f("status", "Status", "Select", "Active\nDelivered\nInactive"), BRANCH],
		SHOP, "Serial No"),
	"Item Sales and Purchase Summary": _report("item", item_sales_purchase,
		"How many of each item were sold and bought.", [FROM, TO, ITEM_GROUP, BRANCH]),
	"Low Stock Summary": _report("item", low_stock,
		"Items at or under their low-stock level.", [ITEM_GROUP, BRANCH], SHOP, "Item"),
	"Rate List": _report("item", rate_list,
		"Every item with its MRP and selling price.", [ITEM_GROUP], SHOP, "Item"),
	"Stock Detail Report": _report("item", stock_detail,
		"One item's stock movement, entry by entry.",
		[f("item_code", "Item", "Link", "Item", reqd=1), FROM, TO, BRANCH], SHOP, "Item"),
	"Stock Summary": _report("item", stock_summary,
		"Stock on hand, with what it cost and what it is worth.", [ITEM_GROUP, BRANCH], SHOP, "Item"),
	"Stock Summary - Godown wise": _report("item", stock_summary_godown,
		"Stock on hand, godown by godown.",
		[f("warehouse", "Godown", "Link", "Warehouse"), ITEM_GROUP, BRANCH], SHOP, "Item"),
	# ---- Party
	"Receivable Ageing Report": _report("party", receivable_ageing,
		"What customers owe, by how late it is.", [AS_ON, PARTY, BRANCH]),
	"Party Report By Item": _report("party", party_report_by_item,
		"Who bought and who supplied, for one item or all.", [FROM, TO, ITEM, BRANCH]),
	"Party Statement (Ledger)": _report("party", party_ledger,
		"One party's account: every bill and every payment, with the running balance.",
		[f("party_type", "Party Type", "Select", "Customer\nSupplier", default="Customer"),
		 f("party", "Party", "Data", reqd=1), FROM, TO, BRANCH], OFFICE, "GL Entry"),
	"Party Wise Outstanding": _report("party", party_outstanding,
		"What each customer owes and what each supplier is owed.",
		[AS_ON, f("show", "Show", "Select", "All\nTo Collect\nTo Pay", default="All"),
		 CUSTOMER_GROUP, BRANCH], OFFICE, "GL Entry"),
	"Sales Summary - Category Wise": _report("party", sales_summary_category,
		"Every sale in the period, for one category of customer or all.",
		[FROM, TO, CUSTOMER_GROUP, BRANCH]),
}

# The four shelves, in myBillBook's order.
SECTIONS = [
	("gst", "GST", "Returns, HSN summaries and tax at source", "chart"),
	("transaction", "Transaction", "Sales, purchases, expenses, cash and profit", "cash"),
	("item", "Item", "Stock, rates and what each item sold", "box"),
	("party", "Party", "Outstanding, ageing and party statements", "users"),
]


def execute_for(name: str, filters=None):
	"""The body of every report folder: `return execute_for("<Report name>", filters)`."""
	spec = REPORTS[name]
	filters = frappe._dict(filters or {})
	wants = {row["fieldname"] for row in spec["filters"]}
	if "from_date" in wants:
		from frappe.utils import get_first_day_of_week

		filters.setdefault("from_date", get_first_day_of_week(nowdate()))
	if "to_date" in wants or "from_date" in wants:
		filters.setdefault("to_date", nowdate())
	if not filters.get("from_date"):
		filters = default_period(filters)
	result = spec["run"](filters)
	return result if len(result) > 2 else (result[0], result[1])
