# Copyright (c) 2026, Acube Innovations Pvt Ltd and contributors
# For license information, please see license.txt
"""The thermal slip, written in the printer's own language.

Everywhere else in this app a document is printed by rendering it to a PDF and
handing that to a driver. That is right for A4 and wrong for a receipt roll,
for two reasons the counter feels immediately.

A thermal printer is a character device. Given text it prints text, instantly,
in its own crisp font, and a line of `-` is a rule across the paper. Given a
PDF it needs a driver that can rasterise one, and if that driver is missing or
wrong — CUPS has picked a 36-inch plotter for this shop's printer twice — it
feeds paper until the roll ends. There is no such failure here: the bytes
below are what the printer prints.

It is also how the slip gets its shape. Double-height for the shop's name, the
figures right-aligned down a fixed column, a cut at the end: all of that is a
few control codes, where in HTML it is a fight with a 72mm page.

The layout follows the slip myBillBook printed for years, same as
`templates/print_formats/pos_receipt.html`, because customers know it.
"""

import base64

import frappe
from frappe import _
from frappe.utils import cint, flt, fmt_money, getdate

from a3_retail.api import require_permission
from a3_retail.api.staff import _me

ESC, GS = b"\x1b", b"\x1d"
INIT = ESC + b"@"
LEFT, CENTRE = ESC + b"a\x00", ESC + b"a\x01"
BOLD_ON, BOLD_OFF = ESC + b"E\x01", ESC + b"E\x00"
BIG, NORMAL = ESC + b"!\x30", ESC + b"!\x00"
CUT = b"\n\n\n\n" + GS + b"V\x01"

# A 3 inch roll prints 48 characters of the standard font, a 2 inch roll 32.
WIDTHS = {"2 inch": 32, "3 inch": 48}


@frappe.whitelist()
def thermal_bytes(invoice: str) -> dict:
	"""The slip for this bill, ready to send straight to a thermal printer."""
	me = _me()
	require_permission("Sales Invoice", "read")
	doc = frappe.get_doc("Sales Invoice", invoice)
	if doc.docstatus != 1:
		frappe.throw(_("That bill has not been submitted yet."), title=_("Not yet"))
	_must_be_mine(doc, me)

	profile = frappe.db.get_value(
		"Branch Profile", {"branch": me.branch},
		["trade_name", "contact_no", "gstin", "invoice_terms", "thermal_paper",
		 "show_bill_time", "show_shop_number", "show_item_description",
		 "show_previous_balance", "serial_wording"], as_dict=True) or frappe._dict()

	width = WIDTHS.get(profile.get("thermal_paper") or "3 inch", 48)
	return {
		"invoice": doc.name,
		"data": base64.b64encode(_slip(doc, profile, width)).decode(),
	}


def _must_be_mine(doc, me):
	"""A counter prints its own branch's bills and no one else's."""
	branch = getattr(doc, "branch", None)
	if branch and branch != me.branch:
		frappe.throw(_("That bill belongs to another branch."), frappe.PermissionError)


# --------------------------------------------------------------- the slip


def _slip(doc, profile, width: int) -> bytes:
	out = [INIT, CENTRE]

	shop = profile.get("trade_name") or doc.company
	out += [BIG, _line(shop[:width // 2]), NORMAL]
	if cint(profile.get("show_shop_number")) and profile.get("contact_no"):
		out.append(_line(f"Phone: {profile.contact_no}"))
	if profile.get("gstin"):
		out.append(_line(f"GSTIN: {profile.gstin}"))
	out += [_rule(width), BOLD_ON, _line("TAX INVOICE"), BOLD_OFF, _rule(width), LEFT]

	out.append(_pair("Invoice No", doc.name, width))
	out.append(_pair("Date", getdate(doc.posting_date).strftime("%d/%m/%Y"), width))
	if cint(profile.get("show_bill_time")):
		out.append(_pair("Time", str(doc.posting_time)[:5], width))
	name = doc.customer_name or doc.customer or ""
	if name:
		out.append(_pair("Bill To", name[:width - 10], width))
	mobile = frappe.db.get_value("Customer", doc.customer, "a3_mobile_no") \
		if doc.customer else None
	if mobile:
		out.append(_pair("Mobile", mobile, width))

	out.append(_rule(width))
	out += _items(doc, profile, width)
	out.append(_rule(width))
	out += _totals(doc, profile, width)

	terms = profile.get("invoice_terms")
	if terms:
		out.append(_rule(width))
		for line in _wrap(terms.replace("\r", " ").replace("\n", " "), width):
			out.append(_line(line))

	out += [b"\n", CENTRE, _line("Thank you, please visit again"), LEFT, CUT]
	return b"".join(out)


def _items(doc, profile, width: int) -> list:
	out = [BOLD_ON, _line(_columns("Item", "Qty", "Rate", "Amount", width)), BOLD_OFF]
	for row in doc.items:
		label = (row.item_name or row.item_code or "")[:width]
		out.append(_line(label))
		out.append(_line(_columns("", _num(row.qty), _num(row.rate),
		                          _num(row.amount), width)))
		if cint(profile.get("show_item_description")) and row.description:
			plain = frappe.utils.strip_html(row.description).strip()
			for line in _wrap(plain, width - 2)[:2]:
				out.append(_line("  " + line))
		for serial in _serials(row):
			out.append(_line(f"  {profile.get('serial_wording') or 'Serial'}: {serial}"))
	return out


def _totals(doc, profile, width: int) -> list:
	out = []
	if flt(doc.total_taxes_and_charges):
		out.append(_pair("Subtotal", _num(doc.net_total), width))
		for tax in doc.taxes:
			if flt(tax.tax_amount):
				out.append(_pair(tax.description[:width - 14],
				                 _num(tax.tax_amount), width))
	if flt(doc.discount_amount):
		out.append(_pair("Discount", "-" + _num(doc.discount_amount), width))
	out += [BOLD_ON, BIG,
	        _line(_pairtext("TOTAL", _num(doc.grand_total), width // 2)),
	        NORMAL, BOLD_OFF]
	paid = flt(doc.grand_total) - flt(doc.outstanding_amount)
	if paid:
		out.append(_pair("Paid", _num(paid), width))
	if flt(doc.outstanding_amount) > 0:
		out += [BOLD_ON, _pair("Still owed", _num(doc.outstanding_amount), width),
		        BOLD_OFF]
	if cint(profile.get("show_previous_balance")) and doc.customer:
		before = _owed_before(doc)
		if before:
			out.append(_pair("Owed before this", _num(before), width))
	return out


def _owed_before(doc) -> float:
	"""What the customer owed the moment before this bill was raised."""
	rows = frappe.db.sql("""
		select sum(gle.debit - gle.credit) from `tabGL Entry` gle
		where gle.party_type = 'Customer' and gle.party = %s
		  and gle.is_cancelled = 0 and gle.voucher_no != %s
		  and gle.posting_date <= %s
	""", (doc.customer, doc.name, doc.posting_date))
	return flt(rows[0][0]) if rows else 0.0


def _serials(row) -> list:
	raw = (row.get("serial_no") or "").replace(",", "\n")
	return [s.strip() for s in raw.split("\n") if s.strip()][:4]


# -------------------------------------------------------------- the ruler


def _line(text: str) -> bytes:
	return (text + "\n").encode("cp437", "replace")


def _rule(width: int) -> bytes:
	return _line("-" * width)


def _pairtext(label: str, value: str, width: int) -> str:
	"""A label on the left and its figure hard against the right margin."""
	room = max(1, width - len(label) - len(value))
	return f"{label}{' ' * room}{value}"[:width]


def _pair(label: str, value: str, width: int) -> bytes:
	return _line(_pairtext(label, str(value), width))


def _columns(item: str, qty: str, rate: str, amount: str, width: int) -> str:
	"""Four fixed columns, so the figures line up all the way down the slip."""
	money_w = 10 if width >= 48 else 8
	qty_w = 6 if width >= 48 else 5
	item_w = width - (qty_w + money_w * 2)
	return (f"{item[:item_w]:<{item_w}}{qty:>{qty_w}}"
	        f"{rate:>{money_w}}{amount:>{money_w}}")


def _num(value) -> str:
	return fmt_money(flt(value), currency=None).replace("₹", "").strip()


def _wrap(text: str, width: int) -> list:
	words, lines, line = (text or "").split(), [], ""
	for word in words:
		if len(line) + len(word) + 1 > width:
			if line:
				lines.append(line)
			line = word[:width]
		else:
			line = f"{line} {word}".strip()
	if line:
		lines.append(line)
	return lines
