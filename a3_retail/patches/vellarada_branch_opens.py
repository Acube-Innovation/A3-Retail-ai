# Copyright (c) 2026, Acube Innovations Pvt Ltd and contributors
# For license information, please see license.txt
"""Open the Vellarada shop — three tills, laid out like Udayankulangara.

A third shop joins Parassala and Udayankulangara, at the Vellarada junction
opposite the KSRTC bus stand. It has the same three counters the other two
have: a Sales till, an Accessories till and a Service bench, each its own
Branch so a bill, a repair and a stock count can be read per counter rather
than per shop.

**Each till is copied from its opposite number at Udayankulangara** rather
than written out field by field here. A till is some forty settings — the
GSTIN, the price list, the hours, the receipt's bank line, whether the
thermal roll is the default — and typing them again is how two shops end up
quietly different. Only what is actually Vellarada's own is set here: the
name, the code, the site, its address, and the shelves and cost centres it
keeps its own numbers in.

**No stock.** The warehouses are created empty and nothing is posted into
them. The shop will move or receive its own stock, and an opening balance
invented here would be wrong the moment it was written.

What is deliberately left blank:

- **The Google review code.** Vellarada is a different listing from the other
  two, and nobody has given us its link. A wrong one sends a customer to
  another shop's reviews; blank simply drops the button from the message.
- **`receives_stock_from`.** Parassala and Udayankulangara both leave it
  blank, and guessing a supplying warehouse would quietly steer transfers.

Safe to run again: anything already on file is left exactly as it is.
"""

import frappe

SITE = "VLD"

ADDRESS = {
	"address_title": "PhoneXpert Vellarada",
	"address_type": "Billing",
	"address_line1": "Opposite KSRTC Bus Stand, Vellarada Junction",
	"address_line2": "Vellarada",
	"city": "Thiruvananthapuram",
	"state": "Kerala",
	"pincode": "695505",
	"country": "India",
}

# Each new till, and the Udayankulangara one it is copied from. The codes keep
# the shop's own convention — SL/AC/SV for the counter, a letter for the site,
# so SLP/SLU become SLV and so on. Branch Profile caps the code at four.
TILLS = [
	{"branch": "PhoneXpert Sales VLD", "code": "SLV", "like": "PhoneXpert Sales UK"},
	{"branch": "PhoneXpert Accessories VLD", "code": "ACV",
	 "like": "PhoneXpert Accessories UK"},
	{"branch": "PhoneXpert Services VLD", "code": "SVV", "like": "PhoneXpert Services UK"},
]

# Settings that belong to the shop, not to this particular counter, and so are
# worth carrying over from the till this one is modelled on.
COPIED = (
	"branch_type", "company", "trade_name", "service_tagline", "invoice_terms",
	"gstin", "state_code", "contact_no", "branch_email",
	"default_price_list", "default_income_account",
	"branch_manager", "service_manager", "default_tat_hours",
	"working_hours_from", "working_hours_to", "weekly_off", "holiday_list",
	"daily_footfall_target", "monthly_sales_target", "monthly_service_target",
	"show_item_description", "show_bill_time", "show_previous_balance",
	"show_shop_number", "show_our_signature_box", "show_customer_signature_box",
	"serial_wording", "thermal_by_default", "thermal_paper",
	"bank_holder_name", "bank_account_no", "bank_ifsc", "bank_name",
	"geofence_radius_metres",
)


def execute():
	company = frappe.db.get_single_value("Global Defaults", "default_company")
	if not company:
		return

	address = _address(company)
	opened, already, missing = [], [], []

	for spec in TILLS:
		if frappe.db.exists("Branch", spec["branch"]):
			already.append(spec["branch"])
			continue
		if not frappe.db.exists("Branch Profile", {"branch": spec["like"]}):
			# Without the till it copies there is nothing to copy, and a
			# half-set-up counter is worse than none.
			missing.append(spec["like"])
			continue
		_open_till(spec, company, address)
		opened.append(spec["branch"])

	frappe.db.commit()

	print(f"  Vellarada: {len(opened)} till(s) opened")
	for name in opened:
		print(f"      {name}")
	if already:
		print(f"  already on file, left alone: {', '.join(already)}")
	if missing:
		print(f"  !! could not copy from: {', '.join(missing)} — those tills "
		      "are not on this site, so the Vellarada ones were not made")
	if opened:
		print("  warehouses are empty on purpose — move or receive stock in "
		      "the usual way")


def _open_till(spec, company, address):
	frappe.get_doc({"doctype": "Branch", "branch": spec["branch"]}).insert(
		ignore_permissions=True)

	warehouse = _warehouse(spec["branch"], company)
	sales_cc = _cost_center(f"{spec['branch']} Sales", company)
	service_cc = _cost_center(f"{spec['branch']} Service", company)
	like = frappe.get_doc("Branch Profile", {"branch": spec["like"]})

	profile = frappe.new_doc("Branch Profile")
	profile.branch = spec["branch"]
	profile.branch_code = spec["code"]
	profile.site = SITE
	profile.is_active = 1
	profile.is_head_office = 0
	profile.company = company
	profile.address = address

	for field in COPIED:
		if profile.meta.has_field(field) and like.get(field):
			profile.set(field, like.get(field))

	# Its own shelves and its own cost centres, so Vellarada's stock and
	# Vellarada's profit are readable on their own.
	profile.cost_center = sales_cc
	profile.sales_cost_center = sales_cc
	profile.service_cost_center = service_cc
	for field in ("default_warehouse", "service_warehouse", "damaged_warehouse",
	              "used_device_warehouse"):
		if profile.meta.has_field(field) and like.get(field):
			profile.set(field, warehouse)
	# Goods in transit is shared across the company, so it is taken as it is.
	if like.get("transit_warehouse"):
		profile.transit_warehouse = like.transit_warehouse

	profile.flags.ignore_permissions = True
	profile.insert(ignore_permissions=True)


def _address(company: str) -> str | None:
	"""The shop's address, made once and shared by its three tills."""
	existing = frappe.db.get_value("Address", {"address_title": ADDRESS["address_title"]},
	                               "name")
	if existing:
		return existing

	doc = frappe.new_doc("Address")
	doc.update(ADDRESS)
	# India Compliance reads the state off the address to decide the place of
	# supply, and writes it back from the GSTIN if it is missing.
	if doc.meta.has_field("gst_state"):
		doc.gst_state = ADDRESS["state"]
	if doc.meta.has_field("gst_state_number"):
		doc.gst_state_number = "32"
	gstin = frappe.db.get_value("Branch Profile", {"branch": "PhoneXpert Sales UK"}, "gstin")
	if gstin and doc.meta.has_field("gstin"):
		# Same company, same state, so the same registration serves it.
		doc.gstin = gstin
	doc.flags.ignore_permissions = True
	doc.insert(ignore_permissions=True)
	return doc.name


def _cost_center(label: str, company: str) -> str:
	abbr = frappe.db.get_value("Company", company, "abbr")
	name = f"{label} - {abbr}"
	if frappe.db.exists("Cost Center", name):
		return name

	doc = frappe.new_doc("Cost Center")
	doc.cost_center_name = label
	doc.company = company
	doc.is_group = 0
	doc.parent_cost_center = (
		frappe.db.get_value("Cost Center",
		                    {"company": company, "is_group": 1,
		                     "cost_center_name": ["like", "%PhoneXpert%"]}, "name")
		or frappe.db.get_value("Cost Center", {"company": company, "is_group": 1}, "name"))
	doc.flags.ignore_permissions = True
	doc.insert(ignore_permissions=True)
	return doc.name


def _warehouse(branch: str, company: str) -> str:
	"""An empty shelf. Nothing is posted into it here — the shop moves or
	receives its own stock."""
	abbr = frappe.db.get_value("Company", company, "abbr")
	name = f"{branch} - {abbr}"
	if frappe.db.exists("Warehouse", name):
		return name

	doc = frappe.new_doc("Warehouse")
	doc.warehouse_name = branch
	doc.company = company
	doc.is_group = 0
	parent = frappe.db.get_value("Warehouse", {"company": company, "is_group": 1}, "name")
	if parent:
		doc.parent_warehouse = parent
	doc.flags.ignore_permissions = True
	doc.insert(ignore_permissions=True)
	return doc.name
