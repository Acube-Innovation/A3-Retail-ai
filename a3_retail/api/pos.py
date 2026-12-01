# Copyright (c) 2026, Acube Innovations Pvt Ltd and contributors
# For license information, please see license.txt
"""Counter billing for the branch app (`/retail/sales`).

Everything here answers for the signed-in employee's own branch: `_me()` returns
the employee, `_branch()` the branch, and no endpoint accepts a branch from the
caller except `stock_elsewhere`, which is a read-only availability lookup — a
counter that cannot see other branches can never raise a transfer (scope 6.1).

The invoice itself is created as the signed-in user, not with elevated rights, so
the selling guards in `overrides/sales_invoice.py` apply exactly as they do in
the desk: IMEI on every device line, the minimum selling price, a sales person on
the bill (scope 2.5, step 12 P1–P9).
"""

import re

import frappe
from frappe import _
from frappe.utils import cint, flt, fmt_money, formatdate, getdate, nowdate

from a3_retail.api import require_permission
from a3_retail.api.customer import normalize_mobile
from a3_retail.api.staff import _me
from a3_retail.overrides.transactions import MARGIN_ITEM
from a3_retail.utils import tax, used

CART_LIMIT = 40


def _branch() -> str:
	return _me().branch


def _profile(branch: str) -> dict:
	profile = frappe.db.get_value(
		"Branch Profile",
		{"branch": branch},
		["name", "branch", "default_warehouse", "pos_profile", "default_price_list",
		 "default_income_account", "sales_cost_center", "cost_center"],
		as_dict=True,
	) or frappe._dict()
	profile.default_price_list = _price_list(profile)
	profile.prices_include_tax = prices_include_tax(
		frappe.db.get_single_value("Global Defaults", "default_company"))
	return profile


def prices_include_tax(company: str) -> bool:
	"""Does the selling price already carry GST?

	The shop quotes an all-in price, so the outward GST templates back the tax out
	of the rate rather than adding it on. The counter's running total has to do the
	same arithmetic as the invoice, or the screen and the printed bill disagree —
	so this is read from the template rather than assumed on either side.
	"""
	if not company:
		return False
	name = frappe.db.get_value(
		"Sales Taxes and Charges Template",
		{"title": "Output GST In-state 18%", "company": company}, "name",
	)
	if not name:
		return False
	return bool(frappe.db.get_value(
		"Sales Taxes and Charges",
		{"parent": name, "parenttype": "Sales Taxes and Charges Template"},
		"included_in_print_rate",
	))


def _price_list(profile) -> str | None:
	"""Whichever selling list this branch actually prices against.

	A branch may have none set — fall back through its POS Profile and the
	company default before guessing, because a catalogue showing ₹0 is worse
	than useless at a counter.
	"""
	candidates = [
		profile.get("default_price_list"),
		frappe.db.get_value("POS Profile", profile.get("pos_profile"), "selling_price_list")
		if profile.get("pos_profile") else None,
		frappe.db.get_single_value("Selling Settings", "selling_price_list"),
	]
	for candidate in candidates:
		if candidate and frappe.db.exists("Price List", candidate):
			return candidate

	# Last resort: the selling list that carries the most prices.
	rows = frappe.db.sql(
		"""select p.price_list, count(*) as prices from `tabItem Price` p
		   join `tabPrice List` l on l.name = p.price_list
		   where l.selling = 1 and l.enabled = 1
		   group by p.price_list order by prices desc limit 1""",
		as_dict=True,
	)
	return rows[0].price_list if rows else None


# ---------------------------------------------------------------------------
# Catalogue
# ---------------------------------------------------------------------------
@frappe.whitelist()
def catalogue(query: str = "", item_group: str | None = None, only_in_stock: int = 0,
              limit: int = 60) -> list[dict]:
	"""What the counter can sell, with this branch's quantity and selling price."""
	employee = _me()
	require_permission("Item", "read")
	profile = _profile(employee.branch)

	# Fixed assets (the shop's own scooter, its microscope) are Items too — they
	# are not for sale over the counter.
	conditions = [
		"i.disabled = 0",
		"ifnull(i.is_sales_item, 1) = 1",
		"ifnull(i.is_fixed_asset, 0) = 0",
		# The margin line of a used-phone bill is the bill's own working, put
		# there by the invoice — not something a counter picks off the shelf.
		"i.name != %(margin_item)s",
	]
	values = {"branch": employee.branch, "limit": cint(limit) or 60,
	          "margin_item": MARGIN_ITEM,
	          "price_list": profile.default_price_list or "Standard Selling"}

	if query:
		# A customer names their handset, not the part number: "A50", not
		# "SPR-DSP-A50". So the search also looks at the phones an item fits.
		from a3_retail.utils.compatibility import search_clause, serial_clause

		conditions.append(
			"(i.name like %(query)s or i.item_name like %(query)s or i.brand like %(query)s"
			" or exists (select 1 from `tabItem Barcode` bc"
			"            where bc.parent = i.name and bc.barcode like %(query)s)"
			# An IMEI read off the box has to find its phone here too, not only
			# through the scanner — the counter types them by hand just as often.
			f" or {serial_clause('i', 'query', 'branch')}"
			f" or {search_clause('i')})"
		)
		values["query"] = f"%{query}%"
	if item_group:
		conditions.append("i.item_group = %(item_group)s")
		values["item_group"] = item_group

	rows = frappe.db.sql(
		f"""
		select i.name as item_code, i.item_name, i.item_group, i.brand, i.image,
		       ifnull(i.a3_is_device, 0) as is_device,
		       ifnull(i.a3_is_ew_plan, 0) as is_plan,
		       ifnull(i.a3_is_margin_scheme, 0) as is_used,
		       ifnull(i.has_serial_no, 0) as has_serial,
		       ifnull(i.is_stock_item, 1) as is_stock_item,
		       ifnull(i.a3_min_selling_price, 0) as min_price,
		       ifnull(mine.qty, 0) as branch_qty,
		       ifnull(price.price_list_rate, i.standard_rate) as rate
		from `tabItem` i
		left join (
			select b.item_code, sum(b.actual_qty - ifnull(b.reserved_qty, 0)) qty
			from `tabBin` b join `tabWarehouse` w on w.name = b.warehouse
			where w.custom_branch = %(branch)s group by b.item_code
		) mine on mine.item_code = i.name
		left join `tabItem Price` price on price.item_code = i.name
			and price.price_list = %(price_list)s and ifnull(price.selling, 1) = 1
		where {" and ".join(conditions)}
		order by (ifnull(mine.qty, 0) > 0) desc, i.item_name
		limit %(limit)s
		""",
		values,
		as_dict=True,
	)

	# "In stock here" is a way of browsing, not a way of searching. A counter
	# who has typed a code is asking after one particular thing, and answering
	# "nothing matches that" because the shelf is empty reads as the item
	# having been lost — which is what was reported of T100, a perfectly good
	# item with none on hand at that till. A named search answers with the
	# item, marked "Not here", and the filter applies to browsing as before.
	if cint(only_in_stock) and not (query or "").strip():
		rows = [row for row in rows if flt(row.branch_qty) > 0 or not cint(row.is_stock_item)]

	for row in rows:
		row["rate"] = flt(row["rate"])
		row["sellable"] = bool(flt(row["branch_qty"]) > 0 or not cint(row["is_stock_item"]))
		row["gst_rate"] = _item_gst_rate(row["item_code"])
		row["low_stock"] = bool(cint(row["is_stock_item"]) and 0 < flt(row["branch_qty"]) <= 5)
		row["is_new"] = _is_new(row["item_code"])
	return rows


def _item_gst_rate(item_code: str) -> float:
	"""The rate the line will be taxed at, so the bill can show GST as you type.

	This used to read the largest row in the template and double anything under
	15, on the assumption it had found one half of a CGST/SGST pair. It had not:
	the largest row is the undivided IGST one, so a 12% item was shown as 24%
	and a 5% item as 10%. `utils.tax` reads the row that holds the whole charge.
	"""
	return tax.item_rate(item_code)


def _is_new(item_code: str) -> bool:
	"""A handset launched this year is new to a customer.

	Deliberately not "created recently" — on a freshly seeded site that badges the
	whole catalogue, which tells the counter nothing.
	"""
	model = frappe.db.get_value("Item", item_code, "a3_device_model")
	if not model:
		return False
	launch = frappe.db.get_value("Device Model", model, "launch_year")
	return bool(launch and cint(launch) >= cint(nowdate()[:4]))


@frappe.whitelist()
def item_groups() -> list[str]:
	_me()
	return frappe.get_all(
		"Item Group", filters={"is_group": 0}, pluck="name", order_by="name"
	)


@frappe.whitelist()
def serials(item_code: str, limit: int = 60) -> list[dict]:
	"""IMEIs of this item sitting in this branch, for the counter to pick or scan."""
	employee = _me()
	require_permission("Serial No", "read")

	# What this particular piece was received on and is priced at. The same
	# handset is bought at different costs through the year and priced
	# accordingly, so the counter is told which one it is holding.
	#
	# Asked for only where the columns exist. A deploy and its migration do not
	# always land together, and a counter that cannot sell a phone because a
	# column has not been added yet is a worse failure than one that cannot see
	# which batch it came from — the IMEIs still list, without the extra two.
	dated = frappe.db.has_column("Serial No", "a3_received_on")
	priced = frappe.db.has_column("Serial No", "a3_selling_price")
	received = "coalesce(s.a3_received_on, date(s.creation))" if dated else "date(s.creation)"
	selling = "ifnull(s.a3_selling_price, 0)" if priced else "0"

	return frappe.db.sql(
		f"""
		select s.name as serial_no, coalesce(nullif(s.a3_imei_1, ''), s.name) as imei,
		       s.warehouse,
		       datediff(curdate(), date(s.creation)) as age_days,
		       {received} as received_on,
		       {selling} as selling_price
		from `tabSerial No` s
		join `tabWarehouse` w on w.name = s.warehouse
		where s.item_code = %(item_code)s and s.status = 'Active'
		  and w.custom_branch = %(branch)s
		order by {received}, s.creation
		limit %(limit)s
		""",
		{"item_code": item_code, "branch": employee.branch, "limit": cint(limit) or 60},
		as_dict=True,
	)


@frappe.whitelist()
def scan(code: str) -> dict | None:
	"""Resolve whatever came off the scanner: an IMEI, a serial or an item code."""
	employee = _me()
	code = (code or "").strip()
	if not code:
		return None

	serial = frappe.db.get_value(
		"Serial No",
		{"name": code, "status": "Active"},
		["name", "item_code", "warehouse", "a3_imei_1"],
		as_dict=True,
	) or frappe.db.get_value(
		"Serial No",
		{"a3_imei_1": code, "status": "Active"},
		["name", "item_code", "warehouse", "a3_imei_1"],
		as_dict=True,
	)

	if serial:
		if frappe.db.get_value("Warehouse", serial.warehouse, "custom_branch") != employee.branch:
			frappe.throw(
				_("That handset is in another branch."), title=_("Not in this branch")
			)
		rows = catalogue(query=serial.item_code, limit=1)
		return {"kind": "serial", "serial_no": serial.name,
		        "imei": serial.a3_imei_1 or serial.name,
		        "item": rows[0] if rows else None}

	if frappe.db.exists("Item", code):
		rows = catalogue(query=code, limit=1)
		return {"kind": "item", "item": rows[0] if rows else None}

	# The label on an accessory box carries a barcode, not an IMEI — a 13-digit
	# EAN rather than a 15-digit serial — and it is the commonest thing a counter
	# scans. Without this the scanner finds nothing and the cashier types the name.
	barcoded = frappe.db.get_value("Item Barcode", {"barcode": code}, "parent")
	if barcoded:
		rows = catalogue(query=barcoded, limit=1)
		return {"kind": "item", "barcode": code,
		        "item": rows[0] if rows else None}

	rows = catalogue(query=code, limit=1)
	return {"kind": "item", "item": rows[0]} if rows else None


@frappe.whitelist()
def stock_elsewhere(item_code: str) -> list[dict]:
	"""Where else this model is, so a counter can promise it or ask for it."""
	employee = _me()
	require_permission("Item", "read")

	rows = frappe.db.sql(
		"""
		select w.custom_branch as branch, sum(b.actual_qty - ifnull(b.reserved_qty, 0)) as available
		from `tabBin` b
		join `tabWarehouse` w on w.name = b.warehouse
		where b.item_code = %(item_code)s and w.disabled = 0
		  and ifnull(w.custom_branch, '') != ''
		group by w.custom_branch
		having available > 0
		order by available desc
		""",
		{"item_code": item_code},
		as_dict=True,
	)
	for row in rows:
		row["is_mine"] = row["branch"] == employee.branch
	return rows


@frappe.whitelist()
def request_transfer(item_code: str, source_branch: str, qty: float = 1,
                     remarks: str | None = None) -> dict:
	"""Ask another branch for stock we do not have (scope 6.2)."""
	employee = _me()
	require_permission("Stock Request", "create")

	if source_branch == employee.branch:
		frappe.throw(_("That is this branch."))
	if not frappe.db.exists("Branch", source_branch):
		frappe.throw(_("Unknown branch."))

	doc = frappe.new_doc("Stock Request")
	doc.request_date = nowdate()
	doc.requesting_branch = employee.branch
	doc.source_branch = source_branch
	doc.purpose = "Customer Sale"
	doc.priority = "High"
	doc.append("items", {"item_code": item_code, "qty": flt(qty) or 1, "remarks": remarks})
	# Same rationale as checkout(): the role check is above, and raising a
	# transfer reads warehouse accounts the counter cannot open.
	doc.flags.ignore_permissions = True
	doc.insert(ignore_permissions=True)
	doc.submit()

	return {"stock_request": doc.name, "status": doc.status, "source_branch": source_branch}


# ---------------------------------------------------------------------------
# Customer
# ---------------------------------------------------------------------------
@frappe.whitelist()
def find_customer(mobile_no: str) -> dict | None:
	"""Look a walk-in up by the number they give at the counter."""
	_me()
	require_permission("Customer", "read")

	mobile = normalize_mobile(mobile_no)
	if len(mobile) != 10:
		return None

	name = frappe.db.get_value("Customer", {"a3_mobile_no": mobile}, "name")
	if not name:
		return None

	fields = ["name", "customer_name", "a3_mobile_no", "email_id", "a3_dnc"]
	# So the counter can see at a glance that this one bills as a business.
	if frappe.db.has_column("Customer", "gstin"):
		fields.append("gstin")
	customer = frappe.db.get_value("Customer", name, fields, as_dict=True)
	customer["address"] = _primary_address(name)
	customer["history"] = _history(name)
	return customer


def _primary_address(customer: str) -> dict:
	gstin = "a.gstin," if frappe.db.has_column("Address", "gstin") else ""
	link = frappe.db.sql(
		f"""select a.name, a.address_line1, a.address_line2, a.city, a.state,
		          a.pincode, {gstin} a.address_type
		   from `tabAddress` a
		   join `tabDynamic Link` l on l.parent = a.name
		   where l.link_doctype = 'Customer' and l.link_name = %s
		   order by a.is_primary_address desc, a.modified desc limit 1""",
		customer,
		as_dict=True,
	)
	return link[0] if link else {}


def _history(customer: str) -> dict:
	return {
		"invoices": frappe.db.count("Sales Invoice", {"customer": customer, "docstatus": 1}),
		"repairs": frappe.db.count("Service Job Card", {"customer": customer, "docstatus": 1}),
		"last_seen": frappe.db.get_value(
			"Sales Invoice", {"customer": customer, "docstatus": 1}, "posting_date",
			order_by="posting_date desc",
		),
	}


@frappe.whitelist()
def search_customers(query: str, limit: int = 8) -> list[dict]:
	"""The counter search box: name, phone or email."""
	_me()
	require_permission("Customer", "read")

	query = (query or "").strip()
	if len(query) < 3:
		return []

	return frappe.db.sql(
		"""
		select name, customer_name, a3_mobile_no as mobile_no, email_id
		from `tabCustomer`
		where disabled = 0 and (customer_name like %(q)s or a3_mobile_no like %(q)s
		                        or email_id like %(q)s or name like %(q)s)
		order by modified desc
		limit %(limit)s
		""",
		{"q": f"%{query}%", "limit": cint(limit) or 8},
		as_dict=True,
	)


@frappe.whitelist()
def loyalty(customer: str) -> dict:
	"""What this customer is worth — the counter's version of a loyalty card."""
	_me()
	require_permission("Customer", "read")

	row = frappe.db.sql(
		"""select count(*) as bills, ifnull(sum(base_grand_total), 0) as spend,
		          max(posting_date) as last_bill
		   from `tabSales Invoice`
		   where customer = %s and docstatus = 1 and is_return = 0""",
		customer,
		as_dict=True,
	)[0]
	row["repairs"] = frappe.db.count("Service Job Card", {"customer": customer, "docstatus": 1})
	row["tier"] = ("Gold" if flt(row.spend) >= 100000 else
	               "Silver" if flt(row.spend) >= 25000 else "New")
	return row


@frappe.whitelist()
def save_customer(mobile_no: str, customer_name: str, email: str | None = None,
                  address_line1: str | None = None, city: str | None = None,
                  pincode: str | None = None, state: str | None = None,
                  gstin: str | None = None, pan: str | None = None,
                  mode: str = "edit") -> dict:
	"""Create the walk-in, or fill in what we did not have before.

	A `gstin` makes this a registered buyer and the bill a B2B one. It goes on
	the billing address as well as the customer, because that is where ERPNext
	reads the number it prints and files, and the state it derives place of
	supply from.

	`mode` is what tells the two callers apart, and it matters. The till's Edit
	button and the till's Add customer form both arrive here, and for an edit a
	name typed over an old one has to land. For an add it must not: a counter
	keying a number that is already on file under somebody else was silently
	renaming that customer, so the previous owner of the number lost their name
	and the shop had one record where it thought it had two. An add is refused
	and the existing customer named instead.
	"""
	employee = _me()
	require_permission("Customer", "create")

	from a3_retail.api.customer import (get_or_create, gstin_state, validate_gstin,
	                                    validate_mobile)

	if (mode or "edit").strip().lower() == "create":
		already = frappe.db.get_value(
			"Customer", {"a3_mobile_no": validate_mobile(mobile_no)},
			["name", "customer_name"], as_dict=True)
		if already:
			frappe.throw(
				_("{0} is already on file as {1}. Search for them instead of "
				  "adding a second record.").format(mobile_no, already.customer_name),
				title=_("Customer already exists"))

	gstin = validate_gstin(gstin)
	customer = get_or_create(
		mobile_no=mobile_no, customer_name=customer_name, email=email,
		branch=employee.branch, gstin=gstin, pan=pan,
	)
	name = customer["name"] if isinstance(customer, dict) else customer

	# `get_or_create` does what it says: for somebody already on file it hands
	# the record back untouched. This endpoint is also what the till's Edit
	# button calls, and a correction typed there — a name taken down wrong, an
	# email that has changed — has to reach the record, or the counter gets
	# "Customer saved." and nothing happens.
	_apply_edits(name, customer_name, email)

	# A registered buyer is taxed on the state in their GSTIN, not on whatever
	# was typed into the address — that is the figure their own return carries.
	home = gstin_state(gstin) or state or _branch_state(employee.branch)

	# B2B needs an address to hang the GSTIN off, so one is started from the
	# little we have rather than waiting for the counter to type a street.
	if address_line1 or gstin:
		_save_address(name, customer_name, address_line1 or "-", city, pincode,
		              home, gstin=gstin)

	return find_customer(mobile_no) or {"name": name, "customer_name": customer_name}


def _apply_edits(name: str, customer_name: str, email: str | None) -> None:
	"""Write back what the counter typed, where it differs from what is held.

	Only what was actually given. A field left empty means this caller did not
	ask about it — the booking screen sends no email at all — and must not wipe
	what somebody else recorded.
	"""
	changes = {}
	held = frappe.db.get_value("Customer", name,
		["customer_name", "email_id"], as_dict=True) or frappe._dict()

	typed = (customer_name or "").strip()
	if typed and typed != held.get("customer_name"):
		changes["customer_name"] = typed

	typed_email = (email or "").strip()
	if typed_email and typed_email != held.get("email_id"):
		changes["email_id"] = typed_email

	if changes:
		frappe.db.set_value("Customer", name, changes)


def _branch_state(branch: str) -> str | None:
	"""An Indian address needs a state; the walk-in is almost always local.

	The branch's own address is the best answer. Where a branch has none, its
	GST state code says the same thing — 32 is Kerala.
	"""
	from a3_retail.print_helpers import a3_branch_profile

	state = (a3_branch_profile(branch) or {}).get("state")
	if state:
		return state

	code = frappe.db.get_value("Branch Profile", {"branch": branch}, "state_code")
	if not code:
		return None

	try:
		from india_compliance.gst_india.constants import STATE_NUMBERS
	except ImportError:
		return None
	return {number: name for name, number in STATE_NUMBERS.items()}.get(str(code))


def _save_address(customer: str, customer_name: str, line1: str, city: str | None,
                  pincode: str | None, state: str | None = None,
                  gstin: str | None = None):
	existing = _primary_address(customer)
	doc = frappe.get_doc("Address", existing["name"]) if existing.get("name") \
		else frappe.new_doc("Address")

	if not existing.get("name"):
		doc.address_title = customer_name[:100]
		doc.address_type = "Billing"
		doc.is_primary_address = 1
		doc.append("links", {"link_doctype": "Customer", "link_name": customer})

	doc.address_line1 = line1
	# Keep what is held wherever this caller sent nothing. The booking screen
	# sends no city and no PIN at all, and an empty box on one form must not
	# wipe an address another form took down.
	doc.city = city or doc.city or "-"
	doc.state = state or doc.state
	doc.pincode = pincode or doc.pincode
	doc.country = doc.country or "India"
	if gstin and doc.meta.has_field("gstin"):
		# ERPNext prints and files the address's GSTIN, not the customer's.
		doc.gstin = gstin
		if doc.meta.has_field("gst_category"):
			from a3_retail.api.customer import _gst_category

			doc.gst_category = _gst_category(gstin)
	doc.flags.ignore_mandatory = True
	doc.save()


# ---------------------------------------------------------------------------
# Checkout
# ---------------------------------------------------------------------------
@frappe.whitelist()
def checkout(payload) -> dict:
	"""Turn the cart into a submitted invoice, and hand back a print link.

	Created as the signed-in user so every selling guard — IMEI, minimum price,
	sales person — runs exactly as it does in the desk. A payload carrying an
	`invoice` re-fills that draft instead of writing a second one, which is what
	the Bills page hands back when a counter edits a bill it has not taken money
	for yet.
	"""
	employee = _me()
	require_permission("Sales Invoice", "create")

	data = frappe.parse_json(payload) if isinstance(payload, str) else (payload or {})
	invoice, profile, cost_center = _build_invoice(data, employee)

	invoice.flags.ignore_permissions = True
	_save(invoice)

	payable = flt(invoice.rounded_total) or flt(invoice.grand_total)

	# A customer may settle one bill in more than one form — part UPI, the rest in
	# cash. When the counter sends a split, it decides the rows; otherwise the
	# single selected tile does, exactly as before.
	from_split = bool(data.get("payments"))
	if from_split:
		rows = split_payment_rows(data["payments"], payable)
		mode = rows[0]["mode_of_payment"] if len(rows) == 1 else None
		received = sum(flt(r["amount"]) for r in rows)
		banked = {r["mode_of_payment"]: r["account"] for r in rows if r.get("account")}
		if banked and invoice.meta.has_field("a3_split_accounts"):
			invoice.a3_split_accounts = frappe.as_json(banked)
	else:
		mode = resolve_mode(data.get("mode_of_payment") or "Cash")
		raw = data.get("received_amount")

		# An empty box means "the whole bill" — the ordinary case, and what the
		# counter screen fills in by itself. A typed zero means nothing was handed
		# over, which is a credit sale and must not be read as full payment.
		blank = raw is None or (isinstance(raw, str) and not raw.strip())
		received = payable if blank else flt(raw)
		if received < 0:
			frappe.throw(_("Received amount cannot be less than nothing."), title=_("Payment"))

		# Only a cash drawer takes more than the bill and hands change back. A card
		# or a UPI collection is charged what it is charged, so an over-typed
		# figure there would submit an over-paid invoice with a negative
		# outstanding.
		if frappe.db.get_value("Mode of Payment", mode, "type") == "Cash":
			tendered = received
		else:
			tendered = min(received, payable)
		rows = [{"mode_of_payment": mode, "amount": tendered}] if tendered > 0 else []

		# Which bank the collection actually landed in. Only asked of a card, UPI
		# or transfer — cash goes in the drawer, and the drawer is the drawer.
		chosen = (data.get("bank_account") or "").strip()
		if chosen and rows and frappe.db.get_value("Mode of Payment", mode, "type") != "Cash":
			account = frappe.db.get_value(
				"Account", chosen, ["name", "company", "account_type", "is_group"], as_dict=True)
			if not account or account.is_group or account.account_type not in ("Bank", "Cash") \
					or account.company != invoice.company:
				frappe.throw(_("That is not an account this shop banks into."),
				             title=_("Bank account"))
			rows[0]["account"] = account.name
			# Remembered on the invoice because ERPNext rewrites the row's account
			# from the Mode of Payment on every validate; the hook puts it back.
			if invoice.meta.has_field("a3_bank_account"):
				invoice.a3_bank_account = account.name

	settled = sum(flt(r["amount"]) for r in rows)
	# `split_payment_rows` has already accepted the split against its own
	# tolerance; re-judging it here on a tighter one would turn a balanced bill
	# into a credit sale over a rupee of rounding.
	slack = SPLIT_TOLERANCE if from_split else 0.005
	short = settled + slack < payable

	# A split settles through one Payment Entry per line rather than through the
	# invoice's own payment table. The counter has taken money in two or three
	# different forms — some of it from a financier weeks later — and each is a
	# receipt in its own right: an accountant reconciles a bank line against a
	# document, not against a row inside somebody else's invoice.
	if short or from_split:
		invoice.is_pos = 0
		invoice.pos_profile = None
		invoice.set("payments", [])
	else:
		# Replace the payment table rather than appending to it: a POS Profile puts
		# its own default row on the invoice, and adding ours next to it counts the
		# money twice. These rows are what the customer actually handed over —
		# ERPNext works the change out from there.
		invoice.set("payments", rows)

	# The tender is real now; what was parked with the draft no longer describes it.
	if invoice.meta.has_field("a3_held_tender"):
		invoice.a3_held_tender = None

	_stamp_cost_center(invoice, cost_center)
	invoice.save(ignore_permissions=True)
	_submit_invoice(invoice)

	if from_split:
		# What the bill actually owes, read back from the submitted invoice rather
		# than from the figure the rows were built against: rounding moves it, and
		# a receipt may never allocate more than the bill owes.
		invoice.reload()
		owed = flt(invoice.outstanding_amount)

		# Cash is the only line that can be over-tendered, and the excess is change
		# rather than money the shop kept — so the receipts add up to the bill, not
		# to what crossed the counter.
		excess = max(settled - owed, 0)
		lines = []
		for row in rows:
			amount = flt(row["amount"])
			if excess > 0 and frappe.db.get_value(
					"Mode of Payment", row["mode_of_payment"], "type") == "Cash":
				taken = min(excess, amount)
				amount -= taken
				excess -= taken
			lines.append([amount, row["mode_of_payment"], row.get("account")])

		# With no cash line there is nothing to hand change back from, so a split
		# accepted against the rupee of tolerance can still sit a few paise over
		# the bill. Those paise come off the last lines: the shop is owed the bill,
		# not the tender.
		over = sum(line[0] for line in lines) - owed
		for line in reversed(lines):
			if over <= 0:
				break
			taken = min(over, line[0])
			line[0] -= taken
			over -= taken

		for amount, line_mode, account in lines:
			if amount > 0.005:
				_receipt(invoice, amount, line_mode, account)
		invoice.reload()
	elif short and settled > 0:
		invoice.reload()
		_receipt(invoice, min(settled, flt(invoice.outstanding_amount)), mode or "Cash")
		invoice.reload()

	return {
		"invoice": invoice.name,
		"grand_total": flt(invoice.grand_total),
		"change": flt(invoice.get("change_amount")),
		"mode_of_payment": mode or _("Split"),
		"payments": [{"mode_of_payment": r["mode_of_payment"], "amount": flt(r["amount"])}
		             for r in rows],
		"net_total": flt(invoice.net_total),
		"tax": flt(invoice.total_taxes_and_charges),
		"paid": payable - flt(invoice.outstanding_amount),
		"outstanding": flt(invoice.outstanding_amount),
		"customer_name": invoice.customer_name,
		"print_url": print_url(invoice.name),
		# A used handset's bill has one slip — the customer copy — and the
		# counter is told so, rather than offered a receipt that would print
		# what the shop paid for the phone.
		"is_used": used.is_used_bill(invoice),
	}


@frappe.whitelist()
def save_draft(payload) -> dict:
	"""Park the bill without taking money for it.

	The same document, the same guards, one docstatus short — so a counter can
	start a bill, walk away from it, and pick it up from Bills later.
	"""
	employee = _me()
	require_permission("Sales Invoice", "create")

	data = frappe.parse_json(payload) if isinstance(payload, str) else (payload or {})
	invoice, _profile, _cost_center = _build_invoice(data, employee, draft=True)

	if invoice.meta.has_field("a3_held_tender"):
		tender = held_tender(data.get("tender"))
		invoice.a3_held_tender = frappe.as_json(tender) if tender else None

	invoice.flags.ignore_permissions = True
	_save(invoice)

	return {
		"invoice": invoice.name,
		"status": "Draft",
		"grand_total": flt(invoice.grand_total),
		"net_total": flt(invoice.net_total),
		"tax": flt(invoice.total_taxes_and_charges),
		"customer_name": invoice.customer_name,
		# A bill on hold has no print address — it is not a bill yet.
		"print_url": None,
	}


HELD_TENDER_LINES = 10


def held_tender(raw) -> dict | None:
	"""What the counter had typed into the payment panel, kept with a held bill.

	Nothing here is money taken — the draft posts nothing — so it is not judged
	the way `split_payment_rows` judges a checkout: a half-entered split is a
	perfectly good thing to park. It is only trimmed to the shape the counter
	reads back, so a draft cannot carry anything else in this field.
	"""
	if isinstance(raw, str):
		try:
			raw = frappe.parse_json(raw)
		except ValueError:
			return None
	if not isinstance(raw, dict):
		return None

	def text(value, limit=140):
		return str(value or "").strip()[:limit]

	lines = []
	for line in (raw.get("lines") or [])[:HELD_TENDER_LINES]:
		if not isinstance(line, dict) or not text(line.get("mode")):
			continue
		lines.append({
			"mode": text(line.get("mode")),
			"amount": max(flt(line.get("amount")), 0),
			"account": text(line.get("account")),
			"financier": text(line.get("financier")),
			"kind": "emi" if line.get("kind") == "emi" else "",
		})

	received = raw.get("received_amount")
	tender = {
		"split": bool(raw.get("split")) and bool(lines),
		"mode": text(raw.get("mode")) or "Cash",
		# None keeps "the whole bill" apart from a typed figure, as at checkout.
		"received_amount": None if received in (None, "") else max(flt(received), 0),
		"bank_account": text(raw.get("bank_account")),
		"financier": text(raw.get("financier")),
		"lines": lines,
	}
	return tender


def read_held_tender(doc) -> dict | None:
	"""The tender parked with a draft, or None for anything that is not one."""
	if doc.docstatus != 0 or not doc.get("a3_held_tender"):
		return None
	return held_tender(doc.a3_held_tender)


@frappe.whitelist()
def load_invoice(invoice: str) -> dict:
	"""A draft, in the shape the counter's own cart uses.

	Editing a bill is the counter re-typing it, so this hands back exactly what
	`checkout` would have been given — not a second representation of an invoice.
	"""
	employee = _me()
	require_permission("Sales Invoice", "read")

	doc = frappe.get_doc("Sales Invoice", invoice)
	if doc.branch and doc.branch != employee.branch:
		frappe.throw(_("That bill belongs to another branch."), title=_("Not this branch"))
	if doc.docstatus != 0:
		frappe.throw(
			_("{0} has been submitted — a bill can only be edited while it is a draft.").format(
				doc.name),
			title=_("Not a draft"),
		)

	lines = []
	for row in doc.get("items") or []:
		# The margin line is the bill's own working, not something the counter
		# put on it; saving the bill writes it again.
		if row.item_code == MARGIN_ITEM:
			continue
		serials = []
		if row.get("serial_no"):
			serials = [s.strip() for s in str(row.serial_no).replace(",", "\n").split("\n")
			           if s.strip()]
		elif row.get("serial_and_batch_bundle"):
			serials = frappe.get_all(
				"Serial and Batch Entry",
				filters={"parent": row.serial_and_batch_bundle}, pluck="serial_no")

		item = frappe.db.get_value(
			"Item", row.item_code,
			["item_name", "image", "a3_min_selling_price", "has_serial_no"], as_dict=True,
		) or frappe._dict()

		lines.append({
			"item_code": row.item_code,
			"item_name": row.item_name or item.item_name,
			"image": item.image,
			"qty": flt(row.qty),
			# A used handset's own line holds only what the shop paid; the
			# counter is handed back the price it typed.
			"rate": (flt(row.a3_gross_rate) / (flt(row.qty) or 1)
			         if row.get("a3_is_margin_scheme") and flt(row.get("a3_gross_rate"))
			         else flt(row.rate)),
			"min_price": flt(item.a3_min_selling_price),
			"gst_rate": _item_gst_rate(row.item_code),
			"has_serial": bool(item.has_serial_no),
			"is_used": cint(row.get("a3_is_margin_scheme")),
			"serials": serials,
		})

	# Hand back every payment row, not just the first — reopening a split bill
	# with only one of its lines would quietly lose the rest.
	paid = [{"mode_of_payment": row.mode_of_payment, "amount": flt(row.amount)}
	        for row in (doc.get("payments") or []) if flt(row.amount) > 0]
	payment = (doc.get("payments") or [None])[0]
	# Who the bill was credited to, handed back as the Employee the counter's
	# picker is keyed on rather than the Sales Person it is stored as. Without
	# it a held bill reopened at the till came back with the seller box empty,
	# and finishing it credited the sale to whoever happened to be signed in
	# rather than to the person who served the customer.
	team = doc.get("sales_team") or []
	sold_by = frappe.db.get_value(
		"Sales Person", team[0].sales_person, "employee") if team else None

	return {
		"payments": paid,
		"is_split": len(paid) > 1,
		"sold_by": sold_by,
		# What was in the payment panel when the bill was held; the counter puts
		# it back exactly instead of starting the tender again.
		"tender": read_held_tender(doc),
		"invoice": doc.name,
		"customer": doc.customer,
		"customer_name": doc.customer_name,
		"mobile_no": doc.contact_mobile or frappe.db.get_value(
			"Customer", doc.customer, "a3_mobile_no"),
		"items": lines,
		"discount_percent": flt(doc.additional_discount_percentage),
		"discount_amount": flt(doc.discount_amount),
		"discount_on": doc.apply_discount_on or "Grand Total",
		# So a bill held yesterday and finished today shows the date it will post
		# under, rather than leaving the counter to assume it is today's.
		"posting_date": str(doc.posting_date),
		"notes": doc.remarks,
		"mode_of_payment": payment.mode_of_payment if payment else "Cash",
		"received_amount": flt(payment.amount) if payment else 0,
		"grand_total": flt(doc.grand_total),
	}


def _build_invoice(data: dict, employee, draft: bool = False):
	"""Fill an invoice from a counter payload — new, or the draft being edited."""
	items = data.get("items") or []
	if not items:
		frappe.throw(_("Add something to the bill first."))
	if len(items) > CART_LIMIT:
		frappe.throw(_("That is more lines than one bill should carry."))
	if not data.get("customer"):
		frappe.throw(_("Add the customer before billing."))

	profile = _profile(employee.branch)

	# A used handset is billed on its own, by IMEI, at one agreed price.
	used_bill = _is_used_cart(items)
	if used_bill:
		items = _used_lines(items, data)

	existing = data.get("invoice")
	if existing:
		invoice = frappe.get_doc("Sales Invoice", existing)
		if invoice.docstatus != 0:
			frappe.throw(
				_("{0} has been submitted — a bill can only be edited while it is a draft.").format(
					invoice.name),
				title=_("Not a draft"),
			)
		if invoice.branch and invoice.branch != employee.branch:
			frappe.throw(_("That bill belongs to another branch."), title=_("Not this branch"))
		invoice.set("items", [])
		invoice.set("payments", [])
		invoice.set("sales_team", [])
		invoice.additional_discount_percentage = 0
		invoice.discount_amount = 0
	else:
		invoice = frappe.new_doc("Sales Invoice")

	invoice.customer = data["customer"]
	invoice.company = frappe.db.get_single_value("Global Defaults", "default_company")
	# A bill keeps the date it was given. A counter that dated a held bill meant
	# that date, so finishing it days later must not quietly restamp it as
	# today — which is what happened before, because the till sent no date and
	# the fallback was today. Order: what the counter sends, else what the draft
	# already says, else today for a bill being started now.
	posting = data.get("posting_date") or (invoice.get("posting_date") if existing
	                                       else None) or nowdate()
	posting = getdate(posting)
	if posting > getdate(nowdate()):
		frappe.throw(_("A bill cannot be dated in the future."), title=_("Date"))
	invoice.posting_date = posting
	invoice.set_posting_time = 1
	invoice.due_date = posting
	invoice.branch = employee.branch
	invoice.update_stock = 1
	invoice.set_warehouse = profile.default_warehouse
	# A draft that says `is_pos` wants a payment table it does not have yet.
	invoice.is_pos = 0 if draft else 1
	if profile.pos_profile and not draft:
		invoice.pos_profile = profile.pos_profile
	if profile.default_price_list:
		invoice.selling_price_list = profile.default_price_list

	cost_center = profile.sales_cost_center or profile.cost_center

	# A counter is usually a shared till: several people serve customers from the
	# same signed-in session, so the bill is credited to whoever actually made the
	# sale rather than to the account that happens to be logged in.
	sales_person = _sales_person(_sold_by(data, employee))
	if sales_person:
		invoice.append("sales_team", {"sales_person": sales_person, "allocated_percentage": 100})

	# A protection plan is sold with the handset and claimed against months
	# later, by which time the bill is the only record of whose programme it
	# was. Checked rather than trusted: the box is a picker, but the payload is
	# the browser's and an unknown name would fail on save with nothing useful
	# said about why.
	insured_by = (data.get("insured_by") or "").strip()
	if used_bill:
		# A used handset is sold as it stands; no insurer's plan rides on it.
		insured_by = ""
		if invoice.meta.has_field("a3_insured_by"):
			invoice.a3_insured_by = None
	if insured_by and invoice.meta.has_field("a3_insured_by"):
		if not frappe.db.exists("Insurance Partner", insured_by):
			frappe.throw(_("{0} is not on the list of insurers.").format(insured_by),
			             title=_("Insured by"))
		invoice.a3_insured_by = insured_by

	for row in items:
		line = invoice.append(
			"items",
			{
				"item_code": row.get("item_code"),
				"qty": flt(row.get("qty")) or 1,
				"rate": flt(row.get("rate")),
			},
		)
		if frappe.get_cached_value("Item", row.get("item_code"), "is_stock_item"):
			line.warehouse = profile.default_warehouse
		if cost_center:
			line.cost_center = cost_center
		serial_numbers = [s for s in (row.get("serials") or []) if s]
		if serial_numbers:
			line.use_serial_batch_fields = 1
			line.serial_no = "\n".join(serial_numbers)

	# A shop that quotes an all-in price discounts off the all-in price: take 500
	# off and the customer pays 500 less. Discounting the net instead moves the
	# bill by 500 plus the tax on it, which is not what was agreed at the counter.
	discount_on = str(data.get("discount_on") or "Grand Total")
	if discount_on not in ("Net Total", "Grand Total"):
		frappe.throw(_("Choose whether the discount comes off the grand total or the amount before tax."),
		             title=_("Discount"))

	if used_bill:
		# Already taken off the handset's own price by `_used_lines`: the margin
		# is measured from what the customer pays, so the discount has to be
		# inside that figure and not a separate line under it.
		pass
	elif flt(data.get("discount_percent")):
		invoice.apply_discount_on = discount_on
		invoice.additional_discount_percentage = flt(data["discount_percent"])
	elif flt(data.get("discount_amount")):
		invoice.apply_discount_on = discount_on
		invoice.discount_amount = flt(data["discount_amount"])

	# Which bank is settling this bill, when it is financed.
	partner = (data.get("financier") or "").strip()
	if partner and invoice.meta.has_field("a3_finance_partner"):
		if not frappe.db.exists("Finance Partner", partner):
			frappe.throw(_("That bank is not set up."), title=_("Financier"))
		invoice.a3_finance_partner = partner

	if data.get("notes"):
		invoice.remarks = str(data["notes"])[:500]

	# Branch staff hold a User Permission on Cost Center, and strict user
	# permissions reject a *blank* one just as firmly as a foreign one. Fill every
	# cost-center field before the permission check runs at insert — which is also
	# what puts the sale in the branch P&L (scope 11.1).
	invoice.set_missing_values()
	_keep_counter_rates(invoice, items)
	# `set_missing_values` re-reads the tax template from the POS Profile, so the
	# rate the basket actually carries is applied after it, not before.
	_apply_gst(invoice, employee.branch)
	_stamp_cost_center(invoice, cost_center)

	return invoice, profile, cost_center


def _is_used_cart(items: list[dict]) -> bool:
	"""Is this a used-handset bill? Refused if it is only partly one."""
	flags = [used.is_used(row.get("item_code")) for row in items]
	if not any(flags):
		return False
	if not all(flags):
		frappe.throw(
			_("A used phone has to be billed on its own. Its GST is charged "
			  "only on the margin, which cannot be worked out on the same bill "
			  "as new stock — take the other items off and bill them separately."),
			title=_("Bill the used phone separately"))
	return True


def _used_lines(items: list[dict], data: dict) -> list[dict]:
	"""The lines of a used bill, each at the price the customer really pays.

	Every piece needs its IMEI, because what the shop paid is recorded against
	the handset and not against the model. And a discount is folded into the
	price here rather than left for the invoice to apply: the GST is on price
	less cost, so a discount applied afterwards would leave the tax standing on
	a margin the shop never earned.
	"""
	lines = [dict(row) for row in items]
	for row in lines:
		qty = flt(row.get("qty")) or 1
		serials = [s for s in (row.get("serials") or []) if s]
		if len(serials) < qty:
			frappe.throw(
				_("Pick the IMEI of {0}. Every used phone is priced on its own, "
				  "and its number is how its purchase price is found.")
				.format(frappe.get_cached_value("Item", row.get("item_code"), "item_name")
				        or row.get("item_code")),
				title=_("IMEI needed"))

	total = sum(flt(row.get("rate")) * (flt(row.get("qty")) or 1) for row in lines)
	if flt(data.get("discount_percent")):
		discount = total * min(flt(data["discount_percent"]), 100) / 100
	else:
		discount = min(flt(data.get("discount_amount")), total)
	if discount > 0 and total > 0:
		keep = (total - discount) / total
		for row in lines:
			row["rate"] = flt(flt(row.get("rate")) * keep, 2)
	return lines


@frappe.whitelist()
def used_bill_tax(payload) -> dict:
	"""The GST a used-handset bill will carry, for the counter's running total.

	The screen cannot work this out for itself: the tax is on price less what
	the shop paid, and what the shop paid is not something the browser is
	told. It is handed the answer instead, worked out the way the invoice will
	work it out.
	"""
	employee = _me()
	require_permission("Sales Invoice", "create")

	data = frappe.parse_json(payload) if isinstance(payload, str) else (payload or {})
	items = [row for row in (data.get("items") or []) if row.get("item_code")][:CART_LIMIT]
	if not items or not all(used.is_used(row.get("item_code")) for row in items):
		return {"gst": 0, "rate": 0, "total": 0, "waiting": []}

	company = frappe.db.get_single_value("Global Defaults", "default_company")
	inclusive = prices_include_tax(company)

	# Before the IMEI is picked there is no cost to measure from, so the line
	# is priced without tax and named, rather than the whole call refused.
	ready, waiting = [], []
	for row in items:
		qty = flt(row.get("qty")) or 1
		if len([s for s in (row.get("serials") or []) if s]) < qty:
			waiting.append(row.get("item_code"))
		else:
			ready.append(row)

	total = sum(flt(row.get("rate")) * (flt(row.get("qty")) or 1) for row in items)
	if flt(data.get("discount_percent")):
		discount = total * min(flt(data["discount_percent"]), 100) / 100
	else:
		discount = min(flt(data.get("discount_amount")), total)
	keep = (total - discount) / total if total > 0 else 1

	gst = 0.0
	rate = 0.0
	for row in ready:
		code = row.get("item_code")
		qty = flt(row.get("qty")) or 1
		serials = [s for s in (row.get("serials") or []) if s]
		for serial in serials:
			# The handset has to be this counter's own before its cost is used.
			warehouse = frappe.db.get_value("Serial No", serial, "warehouse")
			if warehouse and frappe.db.get_value(
					"Warehouse", warehouse, "custom_branch") != employee.branch:
				frappe.throw(_("That handset is in another branch."),
				             title=_("Not in this branch"))
		price = flt(row.get("rate")) * qty * keep
		cost, margin = used.line_margin(code, serials, qty, price)
		if not cost:
			waiting.append(code)
			continue
		line_rate = _item_gst_rate(code)
		rate = max(rate, line_rate)
		gst += margin * line_rate / (100 + line_rate) if inclusive \
			else margin * line_rate / 100

	price = total - discount
	return {
		"gst": flt(gst, 2),
		"rate": rate,
		"total": flt(price if inclusive else price + gst, 2),
		"waiting": waiting,
	}


def _keep_counter_rates(invoice, items: list[dict]):
	"""Put the price the counter typed back on the line.

	`set_missing_values` re-prices every line from whichever selling list ERPNext
	resolves for the customer, which quietly threw away a rate the counter had
	just agreed with someone standing in front of them — and could bill at a
	different figure from the one on the screen. The typed rate wins; the guards
	in `overrides/sales_invoice.py` still decide whether it is allowed to.
	"""
	changed = False
	for line, row in zip(invoice.get("items") or [], items):
		typed = flt(row.get("rate"))
		if not typed or abs(flt(line.rate) - typed) < 0.005:
			continue
		line.price_list_rate = typed
		line.margin_type = ""
		line.margin_rate_or_amount = 0
		line.discount_percentage = 0
		line.discount_amount = 0
		line.rate = typed
		changed = True

	if not changed:
		return

	# A rate typed at the counter is a price somebody agreed with a customer who
	# is standing there. Validate re-applies pricing rules on the way in, which
	# moved that price again — so a hand-priced bill opts out of them rather than
	# being re-discounted behind the counter's back.
	invoice.ignore_pricing_rule = 1
	invoice.calculate_taxes_and_totals()


def _save(invoice):
	"""Insert or update, with permissions bypassed for the same old reason.

	The role check at the endpoint is the gate; the document itself is written
	this way because pricing an invoice makes ERPNext read Account and Cost
	Center records that shop-floor staff are deliberately not allowed to see
	(scope 11.1). Every selling guard in `overrides/sales_invoice.py` still runs
	on validate.
	"""
	if invoice.get("__islocal") is None and invoice.name and frappe.db.exists(
		"Sales Invoice", invoice.name
	):
		invoice.save(ignore_permissions=True)
	else:
		invoice.insert(ignore_permissions=True)


def _apply_gst(invoice, branch: str):
	"""Put the right GST template on the bill and fill its rows."""
	from erpnext.controllers.accounts_controller import get_taxes_and_charges

	template = _tax_template(invoice, branch)
	if not template or invoice.taxes_and_charges == template:
		return

	invoice.taxes_and_charges = template
	invoice.set("taxes", [])
	for row in get_taxes_and_charges("Sales Taxes and Charges Template", template):
		invoice.append("taxes", row)


def _tax_template(invoice, branch: str) -> str | None:
	"""In-state or out-of-state GST at the rate the basket carries (scope 5.2).

	A phone and a charger are both 18%, which is the normal counter case; a
	mixed-rate basket takes the highest rate its lines carry, and the invoice
	shows the split per line either way.
	"""
	company = invoice.company
	rate = _basket_gst_rate(invoice)
	if not rate:
		return None

	kind = "Out-state" if _is_inter_state(invoice, branch) else "In-state"
	for candidate in (f"Output GST {kind} {rate}%", f"Output GST In-state {rate}%"):
		name = frappe.db.get_value(
			"Sales Taxes and Charges Template", {"title": candidate, "company": company}, "name"
		)
		if name:
			return name
	return None


def _is_inter_state(invoice, branch: str) -> bool:
	"""Is this sale leaving the state the branch sells from?

	It decides CGST+SGST against IGST, and getting it wrong does not produce a
	wrong bill — it produces no bill at all, because India Compliance refuses
	the save with "Cannot charge CGST/SGST for inter-state supplies".

	Place of supply is the test, not the buyer's GST number. A registered buyer
	is taxed on the state in their GSTIN, but a walk-in with no GSTIN at all is
	taxed on where the goods are delivered — their address — and reading only
	the GSTIN meant every out-of-state retail customer was billed CGST+SGST and
	the counter could not complete the sale.
	"""
	home = _state_code(frappe.db.get_value("Branch Profile", {"branch": branch}, "state_code"))
	supply = _supply_state_code(invoice)
	return bool(home and supply and home != supply)


def _supply_state_code(invoice) -> str | None:
	"""The two-digit state code this sale is supplied to.

	In the order GST itself reads them: the place of supply if India Compliance
	has already worked one out, then the buyer's registration, then the state on
	the bill-to address. A walk-in with no address at all gives nothing, and the
	caller treats that as a local sale — which it almost always is.
	"""
	place = invoice.get("place_of_supply") if hasattr(invoice, "get") else None
	if place and "-" in str(place):
		return _state_code(str(place).split("-", 1)[0])

	gstin = (invoice.get("billing_address_gstin")
	         or (frappe.db.get_value("Customer", invoice.customer, "gstin")
	             if invoice.customer and frappe.db.has_column("Customer", "gstin") else None))
	if gstin and len(str(gstin)) >= 2 and str(gstin)[:2].isdigit():
		return _state_code(str(gstin)[:2])

	address = invoice.get("customer_address")
	state = frappe.db.get_value("Address", address, "state") if address else None
	if not state and invoice.customer:
		state = (_primary_address(invoice.customer) or {}).get("state")
	return _state_code_for(state)


def _state_code(value) -> str | None:
	"""A state code as GST writes it: two digits, zero-padded. 9 is 09."""
	digits = re.sub(r"\D", "", str(value or ""))
	return digits.zfill(2) if digits else None


def _state_code_for(state_name: str | None) -> str | None:
	"""The code for a state's name, as India Compliance numbers them."""
	name = (state_name or "").strip()
	if not name:
		return None
	try:
		from india_compliance.gst_india.constants import STATE_NUMBERS
	except ImportError:
		return None
	lookup = {key.lower(): number for key, number in STATE_NUMBERS.items()}
	return _state_code(lookup.get(name.lower()))


def _basket_gst_rate(invoice) -> int | None:
	"""The GST rate on the lines, from the HSN each item carries."""
	rates = set()
	for row in invoice.get("items") or []:
		hsn = frappe.get_cached_value("Item", row.item_code, "gst_hsn_code")
		item_rate = frappe.db.get_value("Item", row.item_code, "a3_gst_rate") \
			if frappe.db.has_column("Item", "a3_gst_rate") else None
		if not item_rate and hsn:
			item_rate = frappe.db.get_value(
				"Item Tax Template Detail", {"parent": ["like", "%GST%"]}, "tax_rate"
			)
		rates.add(cint(item_rate) or 18)
	return max(rates) if rates else None


def _submit_invoice(invoice) -> None:
	"""Complete the bill, and translate the one refusal a counter actually meets.

	A bill held from an earlier day cannot be completed once the handset on it
	has been moved between branches since, because on the day of the bill the
	handset was somewhere else. ERPNext says so in a paragraph about stock
	reconciliation with a link into the desk, which the counter cannot open and
	could not act on anyway. The fix is always the same, so say that instead.
	"""
	try:
		invoice.submit()
	except frappe.exceptions.ValidationError as error:
		if "SerialNoExistsInFutureTransaction" not in error.__class__.__name__:
			raise
		moved = _moved_since(invoice)
		# The screen shows every message the request logged, titled by the first,
		# so ERPNext's paragraph has to go or it arrives alongside ours.
		frappe.clear_messages()
		frappe.throw(
			_("This bill is dated {0}, but the handset on it only reached this "
			  "branch on {1}. Change the bill's date to {1} or later, then take "
			  "the payment again.").format(
				formatdate(invoice.posting_date), formatdate(moved or nowdate())),
			title=_("Bill is dated too early"),
		)


def _moved_since(invoice) -> str | None:
	"""The day the last handset on this bill was moved, if one was."""
	serials = [s for row in invoice.items
	           for s in (row.get("serial_no") or "").split("\n") if s.strip()]
	if not serials:
		return None
	return frappe.db.get_value(
		"Stock Ledger Entry",
		{"serial_no": ("in", serials), "is_cancelled": 0,
		 "posting_date": (">", invoice.posting_date)},
		"posting_date", order_by="posting_date desc")


def _stamp_cost_center(invoice, cost_center: str | None):
	from a3_retail.api import stamp_cost_center

	stamp_cost_center(invoice, cost_center)


# The counter's six tiles, mapped to whatever this site actually calls them.
PAYMENT_TILES = {
	"Cash": ["Cash"],
	"Card": ["Credit Card", "Debit Card", "Card"],
	"UPI": ["UPI", "Bharat QR", "Wallet"],
	"Wallet": ["Wallet", "UPI"],
	"EMI": ["EMI", "Bajaj EMI", "Credit Card"],
	"Other": ["Bank Draft", "Cheque", "Cash"],
}


@frappe.whitelist()
def payment_tiles() -> list[dict]:
	"""Which of the six tiles this site can actually take money through."""
	_me()
	return [
		{"tile": tile, "mode": resolve_mode(tile), "available": bool(resolve_mode(tile))}
		for tile in PAYMENT_TILES
	]


# Rounding tolerance for a split. Anything under a rupee is the counter typing
# round figures against a bill that carries paise, not a mistake worth blocking.
SPLIT_TOLERANCE = 1.0


def _strict_mode(label: str) -> str:
	"""Resolve a split line's payment type, or refuse it.

	`resolve_mode` ends by falling back to any enabled Mode of Payment, which is
	safe for the six fixed tiles but not here: a split carries whatever label the
	caller sent, and that fallback would book the money against an unrelated mode
	rather than rejecting it.
	"""
	if frappe.db.exists("Mode of Payment", label):
		return label
	for candidate in PAYMENT_TILES.get(label, []):
		if frappe.db.exists("Mode of Payment", candidate):
			return candidate
	frappe.throw(
		_("This counter cannot take money as {0}.").format(label),
		title=_("Payment type unavailable"),
	)


def split_payment_rows(splits, payable: float) -> list[dict]:
	"""Turn split-tender lines from the counter into invoice payment rows.

	The counter types what the customer actually handed over in each form. Two
	rules decide whether that is acceptable, and both exist because ERPNext will
	otherwise submit a bill nobody can settle later:

	* it must cover the bill — a short split leaves an outstanding balance on a
	  sale the customer has already walked away from;
	* only a cash drawer can take more than the bill, because change comes out of
	  it. An over-tendered card or UPI line posts a negative outstanding instead.
	"""
	# Each line may also name the account it landed in — the bank a card settled
	# into, or the one a financier credits. Lines on the same mode but different
	# accounts stay apart, because they are different balances.
	totals: dict[tuple[str, str | None], float] = {}
	for entry in splits or []:
		label = (entry.get("mode_of_payment") or entry.get("mode") or "").strip()
		amount = flt(entry.get("amount"))
		if not label or amount <= 0:
			continue
		mode = _strict_mode(label)
		account = (entry.get("account") or "").strip() or None
		if account:
			held = frappe.db.get_value(
				"Account", account, ["account_type", "is_group", "company"], as_dict=True)
			if not held or held.is_group or held.account_type not in ("Bank", "Cash"):
				frappe.throw(_("That is not an account this shop banks into."),
				             title=_("Bank account"))
		totals[(mode, account)] = totals.get((mode, account), 0) + amount

	if not totals:
		frappe.throw(
			_("Enter how much the customer paid in each form."),
			title=_("Nothing entered"),
		)

	collected = sum(totals.values())

	# A split that does not cover the bill is a part payment, not a mistake. The
	# customer puts something down and owes the rest, which is what the counter
	# does every day with a deposit — and what the single-tile path has always
	# allowed by typing a smaller figure. The shortfall is left outstanding on
	# the bill, the screen shows it as "Still to pay" before the button is
	# pressed, and the bill shows it after.

	excess = collected - payable
	if excess > SPLIT_TOLERANCE:
		cash = sum(
			amount for (mode, _account), amount in totals.items()
			if frappe.db.get_value("Mode of Payment", mode, "type") == "Cash"
		)
		if excess > cash + SPLIT_TOLERANCE:
			frappe.throw(
				_("The amounts add up to {0}, which is {1} more than the bill. "
				  "Only cash can be over-tendered — reduce the other amounts.").format(
					fmt_money(collected, currency="INR"), fmt_money(excess, currency="INR")),
				title=_("More than the bill"),
			)

	rows = []
	for (mode, account), amount in totals.items():
		row = {"mode_of_payment": mode, "amount": amount}
		if account:
			row["account"] = account
		rows.append(row)
	return rows


def resolve_mode(tile: str) -> str | None:
	"""A tile label to a Mode of Payment that exists here."""
	if frappe.db.exists("Mode of Payment", tile):
		return tile
	for candidate in PAYMENT_TILES.get(tile, []):
		if frappe.db.exists("Mode of Payment", candidate):
			return candidate
	return frappe.db.get_value("Mode of Payment", {"enabled": 1}, "name")


def _sales_person(employee: str | None) -> str | None:
	# Without this guard a blank employee matches the first Sales Person whose
	# own employee link is blank, and the sale is credited to a stranger. The
	# owner's login standing in at a counter has no employee record at all, so
	# this is reachable rather than theoretical.
	if not employee:
		return None
	return frappe.db.get_value("Sales Person", {"employee": employee}, "name")


def _sold_by(data: dict, employee: dict) -> str:
	"""Which employee gets the credit for this bill.

	A branch till is shared, so the counter names the person who served the
	customer. The choice is checked against this branch rather than trusted: a
	till must not be able to credit a sale to another shop's staff.
	"""
	chosen = (data.get("sold_by") or "").strip()
	if not chosen:
		return employee.name

	row = frappe.db.get_value(
		"Employee", chosen, ["name", "branch", "status", "employee_name"], as_dict=True
	)
	if not row or row.status != "Active":
		frappe.throw(_("Pick who made this sale."), title=_("Salesman"))
	if row.branch != employee.branch:
		frappe.throw(
			_("{0} does not work at {1}.").format(row.employee_name, employee.branch),
			title=_("Not this branch"),
		)
	return row.name


@frappe.whitelist()
def branch_staff() -> list[dict]:
	"""Who can be credited with a sale at this counter.

	Only people this branch actually employs, and only those with a Sales Person
	record — without one the invoice is refused at submit, so offering them here
	would just move the failure later.

	`_me()` is the whole guard on purpose. Read on Employee would hand a counter
	the HR record — pay, identity documents, contacts — when all it needs is the
	names of the colleagues standing beside it, which this returns and nothing
	more.
	"""
	employee = _me()

	rows = frappe.get_all(
		"Employee",
		filters={"branch": employee.branch, "status": "Active"},
		fields=["name", "employee_name", "designation"],
		order_by="employee_name",
	)
	out = []
	for row in rows:
		person = frappe.db.get_value(
			"Sales Person", {"employee": row.name}, ["name", "enabled"], as_dict=True
		)
		if not person or not person.enabled:
			continue
		# The till's own service account is not a person who sells.
		if frappe.db.get_value("Employee", row.name, "a3_is_counter_terminal"):
			continue
		out.append({
			"employee": row.name,
			"employee_name": row.employee_name,
			"designation": row.designation or "",
			"sales_person": person.name,
		})
	return out


def print_url(invoice: str, print_format: str | None = None) -> str:
	from urllib.parse import urlencode

	if not print_format:
		# A used handset's bill goes out as its customer copy: one line, the
		# price paid, and no working of the margin on it.
		print_format = "Retail Tax Invoice"
		if frappe.db.exists("Sales Invoice Item",
		                    {"parent": invoice, "a3_is_margin_scheme": 1}):
			print_format = "Used Device Bill"

	# Held bills are drafts. Hiding the button is not enough — the address would
	# still work if somebody kept it — so the refusal lives here too.
	if frappe.db.exists("Sales Invoice", invoice) and \
			cint(frappe.db.get_value("Sales Invoice", invoice, "docstatus")) == 0:
		frappe.throw(
			_("{0} is on hold. Complete the sale before printing it.").format(invoice),
			title=_("Not a bill yet"),
		)

	query = urlencode(
		{
			"doctype": "Sales Invoice",
			"name": invoice,
			"format": print_format,
			"no_letterhead": 0,
			"_lang": "en",
		}
	)
	return f"/api/method/frappe.utils.print_format.download_pdf?{query}"


@frappe.whitelist()
def recent_invoices(limit: int = 10) -> list[dict]:
	"""Today's bills from this counter, so a reprint is one click away."""
	employee = _me()
	require_permission("Sales Invoice", "read")

	rows = frappe.get_all(
		"Sales Invoice",
		filters={"branch": employee.branch, "docstatus": 1, "posting_date": nowdate()},
		fields=["name", "customer_name", "grand_total", "creation"],
		order_by="creation desc",
		limit=cint(limit) or 10,
	)
	for row in rows:
		row["print_url"] = print_url(row["name"])
	return rows


@frappe.whitelist()
def held_invoices(limit: int = 30) -> list[dict]:
	"""This branch's bills on hold — the drafts Hold (F4) saved — newest first.

	Any counter at the branch can pick one up: a held bill is a draft invoice on
	the server, not something kept in one till's browser.
	"""
	employee = _me()
	require_permission("Sales Invoice", "read")

	rows = frappe.get_all(
		"Sales Invoice",
		filters={"branch": employee.branch, "docstatus": 0, "is_return": 0},
		fields=["name", "customer_name", "grand_total", "posting_date", "modified"],
		order_by="modified desc",
		limit=min(cint(limit) or 30, 100),
	)
	for row in rows:
		items = frappe.get_all(
			"Sales Invoice Item", filters={"parent": row["name"]},
			fields=["item_name"], order_by="idx", limit=2, pluck="item_name")
		count = frappe.db.count("Sales Invoice Item", {"parent": row["name"]})
		row["summary"] = (items[0] if items else "") + (f" +{count - 1} more" if count > 1 else "")
	return rows


@frappe.whitelist()
def finance_partners() -> list[dict]:
	"""The banks this shop sells on EMI through.

	The counter only says which bank approved the purchase. Tenure, interest and
	the instalment are settled on the financier's own machine, so none of that is
	asked for here — picking the bank is the whole interaction.
	"""
	_me()
	rows = frappe.get_all(
		"Finance Partner",
		filters={"is_active": 1} if frappe.get_meta("Finance Partner").has_field("is_active") else {},
		fields=["name", "partner_name", "mode_of_payment", "bank_account"],
		order_by="partner_name",
	)
	return [{"partner": r.name, "label": r.partner_name or r.name,
	         "mode_of_payment": r.mode_of_payment,
	         "bank_account": r.bank_account,
	         "bank_label": frappe.db.get_value("Account", r.bank_account, "account_name")
	         if r.bank_account else None} for r in rows]


def _receipt(invoice, amount: float, mode: str, account: str | None = None) -> None:
	"""Receipt one tender against a bill — a Payment Entry of its own.

	`account` is the bank the counter named for this line; without one the Mode
	of Payment's own account is used.
	"""
	from erpnext.accounts.doctype.payment_entry.payment_entry import get_payment_entry

	account = account or frappe.db.get_value(
		"Mode of Payment Account",
		{"parent": mode, "company": invoice.company}, "default_account")
	if not account:
		frappe.throw(
			_("{0} has no account set for this company — head office has to add it once.")
			.format(mode), title=_("Payment"))

	# ERPNext reads the account's balance while building the entry, and branch
	# roles hold select-only on Account on purpose — the chart of accounts is kept
	# off the shop floor. The caller has already been checked for Sales Invoice
	# create, so the mechanical posting runs elevated rather than opening the
	# ledger up to every till.
	actor = frappe.session.user
	frappe.set_user("Administrator")
	try:
		entry = get_payment_entry("Sales Invoice", invoice.name, party_amount=amount)
	finally:
		frappe.set_user(actor)
	entry.mode_of_payment = mode
	entry.paid_to = account
	entry.received_amount = amount
	entry.base_received_amount = amount
	entry.reference_no = invoice.name
	entry.reference_date = invoice.posting_date
	# The money was handed over when the sale happened, not when the sale was
	# keyed in. Without this a bill back-dated to last week puts its own takings
	# in today's cash book, and the bill's timeline shows the opening payment
	# after every later one.
	entry.posting_date = invoice.posting_date
	entry.set_posting_time = 1
	# Branch staff hold a User Permission on Cost Center, and strict permissions
	# refuse a blank one as firmly as a foreign one.
	if invoice.get("cost_center") and entry.meta.has_field("cost_center"):
		entry.cost_center = invoice.cost_center
	for row in entry.get("deductions") or []:
		row.cost_center = invoice.get("cost_center") or row.cost_center
	entry.flags.ignore_permissions = True
	frappe.set_user("Administrator")
	try:
		entry.insert(ignore_permissions=True)
		entry.submit()
	finally:
		frappe.set_user(actor)


@frappe.whitelist()
def bank_accounts() -> list[dict]:
	"""The accounts a card, UPI or transfer collection can land in.

	The shop banks with several — a card machine settles into one, the QR code
	into another — so a counter that could only post to the mode's default would
	leave every balance wrong but one.
	"""
	_me()
	company = frappe.db.get_single_value("Global Defaults", "default_company")
	rows = frappe.db.sql(
		"""
		select name, account_name, account_type
		from `tabAccount`
		where company = %(company)s and is_group = 0 and disabled = 0
		  and account_type in ('Bank', 'Cash')
		order by account_type, account_name
		""",
		{"company": company}, as_dict=True,
	)
	return [{"account": r.name, "label": r.account_name, "kind": r.account_type}
	        for r in rows]


@frappe.whitelist()
def insurers() -> list[str]:
	"""The protection plans this counter can sell against."""
	_me()
	return frappe.get_all("Insurance Partner", filters={"is_active": 1},
	                      pluck="name", order_by="name")


@frappe.whitelist()
def add_insurer(name: str) -> dict:
	"""Record a programme that has only just appeared.

	Kept open to the counter on purpose: a new financier or a maker's own
	scheme turns up every season, and a bill that cannot name the cover it was
	sold with is a claim nobody can trace back in six months.
	"""
	_me()
	require_permission("Insurance Partner", "create")

	name = (name or "").strip()
	if not name:
		frappe.throw(_("Name the insurer."), title=_("Insured by"))
	if frappe.db.exists("Insurance Partner", name):
		return {"name": name, "created": False}

	doc = frappe.new_doc("Insurance Partner")
	doc.partner_name = name
	doc.is_active = 1
	doc.insert()
	return {"name": doc.name, "created": True}
