# Copyright (c) 2026, Acube Innovations Pvt Ltd and contributors
# For license information, please see license.txt
"""Used mobiles: which items they are, what they cost, and how they number.

A used handset is taxed on its margin — selling price less what the shop paid —
and `overrides.transactions.apply_margin_scheme` is what does that to a bill.
This module answers the three questions around it.

**Which items.** Anything filed under the `USED MOBILE` group. Filing it there
is the whole instruction: the item is put under the margin scheme as it is
saved, so nobody has to remember a second tick-box, and an item that was
forgotten is not quietly taxed on its whole price.

**What it cost.** Each handset was bought on its own, so the answer is first
the price recorded against that IMEI when it was taken in. Only where a piece
carries none does the item's Buying price stand in for it.

**How its bill is numbered.** On a series of its own, apart from ordinary
sales, so the used trade can be read, filed and reconciled on its own.
"""

import frappe
from frappe.utils import flt

from a3_retail.utils.mbb_series import FY

USED_GROUP = "USED MOBILE"

# A series of the shop's own shape — PT/SL for sales, so PT/US for used sales
# and PT/UR for what comes back. Thirteen characters at the first bill and
# sixteen at the 9,999th, which is as long as GST lets a document number be.
SALE_SERIES = f"PT/US/{FY}/.#"
RETURN_SERIES = f"PT/UR/{FY}/.#"


def is_used_group(group: str | None) -> bool:
	"""Is this group the used-mobile group, or filed somewhere beneath it?"""
	if not group:
		return False
	if group == USED_GROUP:
		return True
	top = frappe.db.get_value("Item Group", USED_GROUP, ["lft", "rgt"], as_dict=True)
	here = frappe.db.get_value("Item Group", group, ["lft", "rgt"], as_dict=True)
	return bool(top and here and here.lft >= top.lft and here.rgt <= top.rgt)


def mark_used_item(doc, method=None):
	"""`Item.validate` — an item filed under used mobiles is a margin-scheme item."""
	if doc.meta.has_field("a3_is_margin_scheme") and is_used_group(doc.item_group):
		doc.a3_is_margin_scheme = 1


def is_used(item_code: str | None) -> bool:
	if not item_code:
		return False
	return bool(frappe.get_cached_value("Item", item_code, "a3_is_margin_scheme"))


def buying_price(item_code: str) -> float:
	"""The item's Buying price — the fallback for a piece with no cost of its own."""
	rate = frappe.db.get_value(
		"Item Price", {"item_code": item_code, "buying": 1}, "price_list_rate",
		order_by="valid_from desc, modified desc")
	return flt(rate)


def serial_cost(serial_no: str) -> float:
	"""What the shop paid for this one handset."""
	if not frappe.db.has_column("Serial No", "a3_purchase_cost"):
		return 0.0
	return flt(frappe.db.get_value("Serial No", serial_no, "a3_purchase_cost"))


def purchase_total(item_code: str, serials: list[str], qty: float) -> float:
	"""What the shop paid for everything on one bill line.

	Piece by piece where the line names its IMEIs — two handsets of one model
	were bought at two prices — and the Buying price for any piece, or any
	line, that carries no cost of its own. Zero means nothing is known, and the
	caller refuses the sale rather than tax the whole price.
	"""
	qty = abs(flt(qty)) or 1
	fallback = None
	total = 0.0

	for serial in serials[:int(qty)] if serials else []:
		cost = serial_cost(serial)
		if not cost:
			if fallback is None:
				fallback = buying_price(item_code)
			cost = fallback
		if not cost:
			return 0.0
		total += cost

	missing = qty - min(len(serials), qty)
	if missing > 0:
		if fallback is None:
			fallback = buying_price(item_code)
		if not fallback:
			return 0.0
		total += fallback * missing
	return total


def line_margin(item_code: str, serials: list[str], qty: float,
                price: float) -> tuple[float, float]:
	"""(what the line cost, the margin it is taxed on) for one bill line.

	The margin is worked out handset by handset, because the rule is: a loss
	on one phone is ignored, it does not come off the margin on another. Two
	of a model on one line, one sold 5,000 over its cost and one 2,000 under,
	are taxed on 5,000 — not on the 3,000 the line as a whole made.

	`price` is what the customer pays for the whole line. A cost of zero means
	a piece has no purchase price on file at all.
	"""
	qty = abs(flt(qty)) or 1
	each = flt(price) / qty
	costs = []
	fallback = None
	for index in range(int(qty)):
		cost = serial_cost(serials[index]) if index < len(serials) else 0.0
		if not cost:
			if fallback is None:
				fallback = buying_price(item_code)
			cost = fallback
		if not cost:
			return 0.0, 0.0
		costs.append(cost)
	return sum(costs), sum(max(each - cost, 0.0) for cost in costs)


def is_used_bill(doc) -> bool:
	"""Does this bill carry a used handset?"""
	for row in doc.get("items") or []:
		if row.get("a3_is_margin_scheme") or is_used(row.get("item_code")):
			return True
	return False


def series_for(doc) -> str | None:
	"""The used series for a used bill, and nothing for any other."""
	if doc.doctype != "Sales Invoice" or not is_used_bill(doc):
		return None
	return RETURN_SERIES if doc.get("is_return") else SALE_SERIES
