# Copyright (c) 2026, Acube Innovations Pvt Ltd and contributors
# For license information, please see license.txt
"""Test data for the used-mobile counter.

Three used models filed under `USED MOBILE`, each with a Buying and a Selling
price, and six handsets on the Used PSLA shelf — every one bought at its own
price, so the three cases the margin scheme turns on can all be rung up:

    sold above cost   GST on the margin
    sold at cost      no GST
    sold below cost   no GST, and no loss carried anywhere

Not part of the numbered demo seed, and never for a customer's live site: it
puts made-up IMEIs on a real shelf. Run it by name, on a test site:

    bench --site <site> execute a3_retail.demo.used_mobiles.run
    bench --site <site> execute a3_retail.demo.used_mobiles.wipe

Safe to run again — anything already on file is left as it is. `wipe` takes
back only what is still unsold.
"""

import frappe
from frappe.utils import add_days, flt, nowdate

from a3_retail.utils.used import USED_GROUP

BRANCH = "PhoneXpert Used PSLA"
HSN = "85171300"
# Nobody's real name: the assistant a test sale is credited to.
SELLER = "Used Counter Test Assistant"

# item_code, item_name, brand, buying price, selling price
ITEMS = [
	("USED-IPHONE-13-128", "Used iPhone 13 128GB", "Apple", 20000, 25000),
	("USED-GALAXY-S22-128", "Used Galaxy S22 128GB", "Samsung", 15000, 18500),
	("USED-REDMI-NOTE-12", "Used Redmi Note 12 6/128", "Redmi", 6000, 7500),
]

# IMEI, item, what was paid, what it is priced at, bought from, condition.
# 9900… is not a range any maker has been issued, so none of these can ever
# be a real phone's number.
HANDSETS = [
	# Sold as priced: 5,000 margin, GST on that.
	("990001000000011", "USED-IPHONE-13-128", 20000, 25000, "Anand K", "Grade A, box and cable"),
	# Bought dear: priced at exactly what was paid — no margin, no GST.
	("990001000000029", "USED-IPHONE-13-128", 25000, 25000, "Fathima S", "Grade A, battery 91%"),
	# Bought too dear: selling it at the tag is a loss — no GST.
	("990001000000037", "USED-IPHONE-13-128", 27000, 25000, "Joseph M", "Grade B, back glass marked"),
	("990001000000045", "USED-GALAXY-S22-128", 15000, 18500, "Rahul P", "Grade A"),
	("990001000000052", "USED-GALAXY-S22-128", 14000, 18000, "Sneha R", "Grade B, light scratches"),
	("990001000000060", "USED-REDMI-NOTE-12", 6000, 7500, "Vishnu T", "Grade A"),
]


def run():
	from a3_retail.patches.used_mobile_group_and_series import execute as setup

	setup()

	warehouse = frappe.db.get_value("Branch Profile", {"branch": BRANCH},
	                                "used_device_warehouse")
	if not warehouse:
		frappe.throw(f"{BRANCH} has no shelf for used stock — run the migration first.")

	for row in ITEMS:
		_item(*row)
	seller = _assistant()
	taken = [imei for imei, *rest in HANDSETS if _take_in(imei, *rest, warehouse=warehouse)]
	frappe.db.commit()

	print(f"  {len(ITEMS)} used model(s) under {USED_GROUP}")
	print(f"  {SELLER} can be credited with sales at {BRANCH} ({seller})")
	print(f"  {len(taken)} handset(s) taken in at {BRANCH}"
	      f" ({len(HANDSETS) - len(taken)} already there)")
	for imei, item, paid, price, *_rest in HANDSETS:
		margin = max(price - paid, 0)
		print(f"      {imei}  {item:<22} paid {paid:>6,}  priced {price:>6,}"
		      f"  margin {margin:>5,}")


def _assistant() -> str:
	"""Somebody to credit a sale to.

	A bill has to name who made the sale, and that person has to work at the
	counter it is rung up on. The used counters were opened with nobody on
	them, so without this a test sale cannot be finished at all.
	"""
	employee = frappe.db.get_value("Employee", {"employee_name": SELLER}, "name")
	if not employee:
		doc = frappe.new_doc("Employee")
		doc.first_name = SELLER
		doc.employee_name = SELLER
		doc.company = frappe.db.get_single_value("Global Defaults", "default_company")
		doc.date_of_joining = "2026-04-01"
		doc.date_of_birth = "1995-01-01"
		doc.gender = "Male"
		doc.status = "Active"
		doc.branch = BRANCH
		doc.flags.ignore_permissions = True
		doc.flags.ignore_mandatory = True
		doc.insert(ignore_permissions=True)
		employee = doc.name
	if not frappe.db.exists("Sales Person", {"employee": employee}):
		person = frappe.new_doc("Sales Person")
		person.sales_person_name = SELLER
		person.parent_sales_person = frappe.db.get_value(
			"Sales Person", {"is_group": 1}, "name")
		person.employee = employee
		person.enabled = 1
		person.flags.ignore_permissions = True
		person.insert(ignore_permissions=True)
	return employee


def _item(code, name, brand, buying, selling):
	if not frappe.db.exists("Item", code):
		doc = frappe.new_doc("Item")
		doc.item_code = code
		doc.item_name = name
		# Filing it here is what puts it under the margin scheme.
		doc.item_group = USED_GROUP
		doc.stock_uom = "Nos"
		doc.is_stock_item = 1
		doc.has_serial_no = 1
		doc.is_sales_item = 1
		doc.gst_hsn_code = HSN
		if frappe.db.exists("Brand", brand):
			doc.brand = brand
		doc.flags.ignore_permissions = True
		doc.insert(ignore_permissions=True)

	selling_list = (frappe.db.get_single_value("Selling Settings", "selling_price_list")
	                or "Standard Selling")
	buying_list = (frappe.db.get_single_value("Buying Settings", "buying_price_list")
	               or "Standard Buying")
	_price(code, selling_list, selling, selling=1)
	_price(code, buying_list, buying, buying=1)


def _price(code, price_list, rate, selling=0, buying=0):
	if not frappe.db.exists("Price List", price_list):
		return
	if frappe.db.exists("Item Price", {"item_code": code, "price_list": price_list}):
		return
	doc = frappe.new_doc("Item Price")
	doc.item_code = code
	doc.price_list = price_list
	doc.price_list_rate = rate
	doc.selling = selling
	doc.buying = buying
	doc.flags.ignore_permissions = True
	doc.insert(ignore_permissions=True)


def _take_in(imei, item, paid, price, seller, condition, warehouse) -> bool:
	"""Book one handset in at what was paid, the way Buy Used Device does."""
	if frappe.db.exists("Serial No", imei):
		return False

	bought_on = add_days(nowdate(), -7)
	entry = frappe.new_doc("Stock Entry")
	entry.stock_entry_type = "Material Receipt"
	entry.company = frappe.db.get_single_value("Global Defaults", "default_company")
	entry.posting_date = bought_on
	entry.set_posting_time = 1
	if entry.meta.has_field("branch"):
		entry.branch = BRANCH
	entry.remarks = f"Second-hand purchase from {seller} (test data)"
	entry.append("items", {
		"item_code": item, "qty": 1, "t_warehouse": warehouse,
		"basic_rate": flt(paid), "use_serial_batch_fields": 1, "serial_no": imei,
	})
	entry.flags.ignore_permissions = True
	entry.insert(ignore_permissions=True)
	entry.submit()

	meta = frappe.get_meta("Serial No")
	for field, value in {
		"a3_imei_1": imei, "a3_purchase_cost": paid, "a3_selling_price": price,
		"a3_bought_from": seller, "a3_bought_on": bought_on,
		"a3_received_on": bought_on, "a3_device_condition": condition,
	}.items():
		if meta.has_field(field):
			frappe.db.set_value("Serial No", imei, field, value, update_modified=False)
	return True


def wipe():
	"""Take the unsold test handsets back off the shelf."""
	gone = 0
	for imei, item, *_rest in HANDSETS:
		serial = frappe.db.get_value("Serial No", imei, ["status", "warehouse"], as_dict=True)
		if not serial or serial.status != "Active" or not serial.warehouse:
			continue
		entry = frappe.new_doc("Stock Entry")
		entry.stock_entry_type = "Material Issue"
		entry.company = frappe.db.get_single_value("Global Defaults", "default_company")
		if entry.meta.has_field("branch"):
			entry.branch = BRANCH
		entry.remarks = "Used-mobile test data removed"
		entry.append("items", {
			"item_code": item, "qty": 1, "s_warehouse": serial.warehouse,
			"use_serial_batch_fields": 1, "serial_no": imei,
		})
		entry.flags.ignore_permissions = True
		entry.insert(ignore_permissions=True)
		entry.submit()
		gone += 1
	frappe.db.commit()
	print(f"  {gone} test handset(s) taken off the shelf")
