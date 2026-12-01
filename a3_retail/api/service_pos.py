# Copyright (c) 2026, Acube Innovations Pvt Ltd and contributors
# For license information, please see license.txt
"""The service counter (`/retail/service`).

Intake, estimate and hand-over for a device left in for repair, scoped the same
way as the sales counter: `_me()` is the gate, the signed-in employee's branch
answers every question, and no endpoint takes a branch from the caller.

The document behind the screen is the Service Job Card, which already carries
the whole lifecycle — warranty detection, TAT, status transitions, parts and
labour, advance, invoice, delivery OTP. Nothing here re-implements any of that;
it collects what a reception counter can see and hands it to the same routines
the desk uses (scope 3.1–3.9).
"""

import re

import frappe
from frappe import _
from frappe.utils import cint, flt, getdate, nowdate

from a3_retail.api import require_permission
from a3_retail.api.staff import _me

# The six tiles on the screen, in the order they are drawn. Each is a shorthand
# for a repair category the job card already understands.
SERVICE_TYPES = [
	("general", "General Repair", "Hardware - Component", "wrench"),
	("screen", "Screen Repair", "Display", "phone"),
	("battery", "Battery Issue", "Battery", "battery"),
	("water", "Water Damage", "Liquid Damage", "drop"),
	("software", "Software Issue", "Software", "chip"),
	("other", "Other Issue", "Accessory", "file"),
]

CATEGORY_BY_KEY = {key: category for key, _label, category, _icon in SERVICE_TYPES}

# What the counter can charge for, and which table the line belongs in.
LINE_TYPES = {"Part": "parts", "Service": "labour", "Accessory": "parts"}

# The message the customer should get, for where the repair actually is.
TEMPLATE_BY_STATUS = {
	"Open": "job_card_created",
	"Under Diagnosis": "job_card_created",
	"Estimate Sent": "estimate_sent",
	"Estimate Approved": "estimate_approved_ack",
	"Awaiting Parts": "awaiting_parts",
	"Ready for Delivery": "repair_ready",
	"Delivered": "device_delivered",
}


def _branch() -> str:
	return _me().branch


@frappe.whitelist()
def bootstrap() -> dict:
	"""Everything the page needs before the counter touches anything."""
	employee = _me()
	return {
		"branch": employee.branch,
		"service_types": [
			{"key": key, "label": label, "category": category, "icon": icon}
			for key, label, category, icon in SERVICE_TYPES
		],
		"issues": issue_types(),
		"technicians": technicians(),
		"brands": _brands(),
		"device_types": (frappe.get_meta("Service Job Card")
		                 .get_field("device_type").options or "").split("\n"),
		"can_add_model": bool(frappe.has_permission("Device Model", "create")),
		"can_add_make": bool(frappe.has_permission("Brand", "create")),
		# What this shop insists on before it takes someone's device in. The
		# screen asks for these up front rather than at the end of the booking.
		"require_photos": bool(frappe.db.get_single_value("A3 Retail Settings",
		                                                 "require_device_photos")),
		"min_photos": cint(frappe.db.get_single_value("A3 Retail Settings", "min_photos")) or 1,
		"require_signature": bool(frappe.db.get_single_value("A3 Retail Settings",
		                                                     "require_signature")),
		"require_delivery_otp": bool(frappe.db.get_single_value(
			"A3 Retail Settings", "require_delivery_otp")),
		"lead_sources": ["Walk-in", "Phone Call", "WhatsApp", "Website", "Referral"],
		"warranty_types": ["Brand Warranty", "Extended Warranty", "Screen Protection Plan",
		                   "Insurance Claim", "Out of Warranty", "Goodwill/Free"],
	}


def _brands() -> list[str]:
	"""The makes this counter can pick. ERPNext's own test fixtures are not
	makes anybody services, so they stay out of the list."""
	return [
		brand for brand in frappe.get_all("Brand", pluck="name", order_by="name")
		if not brand.startswith("_Test")
	]


@frappe.whitelist()
def issue_types() -> list[dict]:
	"""The problems a counter can pick from, newest data first."""
	_me()
	return frappe.get_all(
		"Service Issue Type",
		filters={"is_active": 1},
		fields=["name", "issue_name", "category", "default_labour_item",
		        "default_part_item", "standard_tat_hours", "requires_data_backup"],
		order_by="category, issue_name",
	)


@frappe.whitelist()
def technicians() -> list[dict]:
	"""Technicians who work at this branch, for the optional assignment.

	A Technician Profile is the proper record — it carries the skills, the level
	and how many jobs the person can hold at once. But a shop that has not
	filled them in yet still has technicians, and an empty dropdown with no
	explanation is how a repair ends up assigned to nobody. So where there are
	no profiles at this branch, the people who hold the Technician role are
	offered instead.
	"""
	employee = _me()
	rows = frappe.get_all(
		"Technician Profile",
		filters={"branch": employee.branch, "is_active": 1},
		fields=["employee", "employee_name"],
		order_by="employee_name",
	)
	if rows:
		return [{"employee": row.employee, "employee_name": row.employee_name}
		        for row in rows]

	return frappe.db.sql(
		"""
		select e.name as employee, e.employee_name
		from `tabEmployee` e
		where e.status = 'Active' and e.branch = %(branch)s
		  and ifnull(e.a3_is_counter_terminal, 0) = 0
		  and exists (select 1 from `tabHas Role` r
		              where r.parent = e.user_id and r.parenttype = 'User'
		                and r.role = 'Technician')
		order by e.employee_name
		""",
		{"branch": employee.branch},
		as_dict=True,
	)


# ---------------------------------------------------------------------------
# The device
# ---------------------------------------------------------------------------
def job_card_for_scan(code: str, branch: str | None = None) -> str | None:
	"""The job card a scanned code belongs to, whole number or sticker code.

	The sticker's barcode does not carry the whole number. `a3_scan_code`
	drops the `JC` and the branch — they are the same on every label a branch
	prints — and encodes `26-00053`, which is a third fewer bars and still
	unique within the branch. So a scan arrives as a tail, not a name, and has
	to be matched as one.

	Scoped to the branch for the same reason the rest of the screen is: two
	branches can both have an `00053`, and the one in front of you is yours.
	"""
	code = (code or "").strip()
	if not code:
		return None

	if frappe.db.exists("Service Job Card", code):
		return code

	# Only a code shaped like a tail is guessed at; an IMEI is fifteen digits
	# and must never be read as a job card.
	if not re.fullmatch(r"\d{2}-\d{3,6}", code):
		return None

	filters = {"name": ("like", f"%-{code}")}
	if branch:
		filters["branch"] = branch
	found = frappe.get_all("Service Job Card", filters=filters, pluck="name",
	                       order_by="creation desc", limit=2)
	# Two matches means the code is not unique here, and picking one of them
	# would send the counter to the wrong repair.
	return found[0] if len(found) == 1 else None


@frappe.whitelist()
def device(code: str) -> dict | None:
	"""Everything the counter should know about the handset in front of it.

	Takes an IMEI, a serial number or a job card number. A device this shop
	sold answers with its own sale — model, purchase date, what went in the box
	— so reception does not have to ask the customer to remember.
	"""
	employee = _me()
	code = (code or "").strip()
	if not code:
		return None

	job_card = job_card_for_scan(code, employee.branch)
	if job_card:
		return booking(job_card)

	serial = frappe.db.get_value(
		"Serial No", {"name": code}, ["name", "item_code", "warehouse", "a3_imei_1", "warranty_expiry_date"],
		as_dict=True,
	) or frappe.db.get_value(
		"Serial No", {"a3_imei_1": code},
		["name", "item_code", "warehouse", "a3_imei_1", "warranty_expiry_date"], as_dict=True,
	)

	if not serial:
		# Not a device this shop sold — the counter still books it in, it just
		# types the model itself.
		return {"known": False, "imei_1": code if code.isdigit() else "",
		        "warranty_type": "Out of Warranty"}

	item = frappe.db.get_value(
		"Item", serial.item_code,
		["item_name", "brand", "a3_device_model", "a3_is_device"], as_dict=True,
	) or frappe._dict()
	model = item.a3_device_model or _guess_model(item)

	sale = _last_sale(serial.name)
	registration = _warranty_registration(serial.name)
	expiry = serial.warranty_expiry_date or (registration or {}).get("ew_expiry_date")
	warranty = _warranty_type(serial.warranty_expiry_date, registration)

	return {
		"known": True,
		"serial_no": serial.name,
		"imei_1": serial.a3_imei_1 or serial.name,
		"item_code": serial.item_code,
		"device_name": item.item_name,
		"brand": item.brand,
		"device_model": model,
		"device_type": _device_type(serial.item_code),
		"purchase_date": str(sale.get("posting_date") or "") if sale else "",
		"purchase_invoice": (sale or {}).get("invoice"),
		"sold_by_us": bool(sale),
		"warranty_type": warranty,
		"warranty_expiry_date": str(expiry or ""),
		"warranty_registration": (registration or {}).get("name"),
		"accessories": _accessories_sold_with(sale),
		"image": frappe.db.get_value("Item", serial.item_code, "image"),
		"history": _service_history(serial.name, employee.branch),
	}


def _guess_model(item) -> str | None:
	"""A catalogue nobody linked still names the model in the item's own name."""
	if not item.get("brand"):
		return None
	name = (item.get("item_name") or "").lower()
	for row in frappe.get_all("Device Model", filters={"brand": item["brand"], "is_active": 1},
	                          fields=["name", "model_name"]):
		if row.model_name and row.model_name.lower() in name:
			return row.name
	return None


@frappe.whitelist()
def device_models(query: str = "", limit: int = 40) -> list[dict]:
	"""Every model the shop services, for a handset we did not sell."""
	_me()
	filters = {"is_active": 1}
	if query:
		filters["name"] = ["like", f"%{query}%"]
	return frappe.get_all(
		"Device Model", filters=filters, fields=["name", "model_name", "brand", "device_type"],
		order_by="brand, model_name", limit=cint(limit) or 40,
	)


@frappe.whitelist()
def create_device_model(brand: str, model_name: str, device_type: str = "Mobile",
                        new_make: int = 0) -> dict:
	"""Name a model the shop has never sold, so it can service one.

	Deliberately thin: a brand, a name and what kind of thing it is. Everything
	else on a Device Model — standard parts, average turnaround — is filled in
	later by whoever owns the service catalogue.
	"""
	_me()
	require_permission("Device Model", "create")

	brand = (brand or "").strip()
	model_name = (model_name or "").strip()
	if not brand or not model_name:
		frappe.throw(_("A model needs a brand and a name."), title=_("Not enough to go on"))

	# However it was typed, an existing make is that make. Without this the
	# catalogue fills up with Vivo, VIVO and vivo, and the models underneath
	# them stop adding up.
	known = frappe.db.sql(
		"select name from `tabBrand` where lower(name) = lower(%s) limit 1", brand)
	if known:
		brand = known[0][0]
	elif cint(new_make):
		require_permission("Brand", "create")
		doc = frappe.new_doc("Brand")
		doc.brand = brand
		doc.insert()
	else:
		frappe.throw(
			_("{0} is not a make this shop carries. Tick “a make we do not have "
			  "yet” if it really is new.").format(brand),
			title=_("Unknown make"),
		)

	name = f"{brand} {model_name}"
	if frappe.db.exists("Device Model", name):
		return {"name": name, "created": False}

	doc = frappe.new_doc("Device Model")
	doc.__newname = name
	doc.model_name = model_name
	doc.brand = brand
	doc.device_type = device_type or "Mobile"
	doc.is_active = 1
	doc.insert()

	return {"name": doc.name, "created": True, "brand": brand,
	        "model_name": model_name, "device_type": doc.device_type}


def _device_type(item_code: str) -> str:
	group = (frappe.db.get_value("Item", item_code, "item_group") or "").lower()
	if "tablet" in group:
		return "Tablet"
	if "wearable" in group or "watch" in group:
		return "Smartwatch"
	if "earbud" in group or "audio" in group:
		return "Earbuds"
	return "Mobile"


def _last_sale(serial_no: str) -> dict | None:
	rows = frappe.db.sql(
		"""
		select si.name as invoice, si.posting_date, si.customer, si.customer_name
		from `tabSales Invoice Item` sii
		join `tabSales Invoice` si on si.name = sii.parent
		join `tabSerial and Batch Entry` sbe on sbe.parent = sii.serial_and_batch_bundle
		where si.docstatus = 1 and sbe.serial_no = %s
		order by si.posting_date desc limit 1
		""",
		serial_no,
		as_dict=True,
	)
	if rows:
		return rows[0]

	# Older stock moved before bundles, or a bundle that was cleared.
	rows = frappe.db.sql(
		"""
		select si.name as invoice, si.posting_date, si.customer, si.customer_name
		from `tabSales Invoice Item` sii
		join `tabSales Invoice` si on si.name = sii.parent
		where si.docstatus = 1 and sii.serial_no like %s
		order by si.posting_date desc limit 1
		""",
		f"%{serial_no}%",
		as_dict=True,
	)
	return rows[0] if rows else None


def _accessories_sold_with(sale: dict | None) -> str:
	"""What went in the box, taken from the same bill."""
	if not sale:
		return ""
	names = frappe.db.sql(
		"""
		select i.item_name from `tabSales Invoice Item` sii
		join `tabItem` i on i.name = sii.item_code
		where sii.parent = %s and ifnull(i.a3_is_device, 0) = 0
		  and ifnull(i.is_stock_item, 1) = 1
		""",
		sale["invoice"],
		pluck=True,
	)
	return ", ".join(names[:4])


def _warranty_registration(serial_no: str) -> dict | None:
	if not frappe.db.exists("DocType", "Warranty Registration"):
		return None
	return frappe.db.get_value(
		"Warranty Registration",
		{"serial_no": serial_no, "docstatus": ["<", 2]},
		["name", "ew_expiry_date", "ew_plan", "brand_warranty_expiry"],
		as_dict=True,
		order_by="creation desc",
	)


def _warranty_type(brand_expiry, registration) -> str:
	today = getdate(nowdate())
	if brand_expiry and getdate(brand_expiry) >= today:
		return "Brand Warranty"
	if registration and registration.get("ew_expiry_date") \
			and getdate(registration["ew_expiry_date"]) >= today:
		return "Extended Warranty"
	return "Out of Warranty"


def _service_history(serial_no: str, branch: str) -> list[dict]:
	return frappe.get_all(
		"Service Job Card",
		filters={"serial_no": serial_no},
		fields=["name", "status", "complaint_description", "received_on"],
		order_by="received_on desc",
		limit=3,
	)


# ---------------------------------------------------------------------------
# The bill of the repair
# ---------------------------------------------------------------------------
@frappe.whitelist()
def search_items(query: str = "", kind: str = "", limit: int = 20) -> list[dict]:
	"""Parts, labour and accessories the counter can add to a repair."""
	employee = _me()
	require_permission("Item", "read")

	groups = {
		"Part": ("Spare Parts",),
		"Service": ("Service Charges",),
		"Accessory": ("Accessories",),
	}
	wanted = groups.get(kind) or tuple(g for pair in groups.values() for g in pair)

	rows = frappe.db.sql(
		"""
		select i.name as item_code, i.item_name, i.item_group, i.gst_hsn_code as hsn,
		       ifnull(i.is_stock_item, 1) as is_stock_item,
		       ifnull(i.standard_rate, 0) as rate,
		       ifnull(bin.qty, 0) as branch_qty
		from `tabItem` i
		left join (
			select b.item_code, sum(b.actual_qty) qty from `tabBin` b
			join `tabWarehouse` w on w.name = b.warehouse
			where w.custom_branch = %(branch)s group by b.item_code
		) bin on bin.item_code = i.name
		where i.disabled = 0 and i.item_group in %(groups)s
		  and (%(query)s = '' or i.name like %(like)s or i.item_name like %(like)s
		       or exists (select 1 from `tabItem Barcode` a3bc
		                  where a3bc.parent = i.name and a3bc.barcode like %(like)s))
		order by i.item_name
		limit %(limit)s
		""",
		{"branch": employee.branch, "groups": wanted, "query": query or "",
		 "like": f"%{query}%", "limit": cint(limit) or 20},
		as_dict=True,
	)

	for row in rows:
		row["rate"] = flt(_selling_rate(row["item_code"])) or flt(row["rate"])
		row["kind"] = ("Service" if row["item_group"] == "Service Charges"
		               else "Accessory" if row["item_group"] == "Accessories" else "Part")
	return rows


def _selling_rate(item_code: str) -> float:
	from a3_retail.api.pos import _price_list, _profile

	price_list = _price_list(_profile(_branch()))
	return flt(frappe.db.get_value(
		"Item Price", {"item_code": item_code, "price_list": price_list, "selling": 1}, "price_list_rate"
	))


# ---------------------------------------------------------------------------
# Intake
# ---------------------------------------------------------------------------
#: Where a new line item belongs, by what the counter says it is.
LINE_GROUPS = {
	"Part": "Spare Parts",
	"Service": "Service Charges",
	"Accessory": "Accessories",
}


@frappe.whitelist()
def create_line_item(item_name: str, kind: str = "Part", rate: float = 0,
                     hsn_code: str | None = None, brand: str | None = None) -> dict:
	"""Catalogue a part or a charge without leaving the repair.

	A bench meets a part the shop has never bought before — a connector, a
	flex — and a charge nobody wrote down. Sending the technician to the stock
	screen to name it, then back here to add it, is how the line ends up typed
	into the complaint box instead.

	The item itself is made by `stock_control.create_item`, so one catalogued
	here and one catalogued at the counter are the same kind of record.
	"""
	employee = _me()
	require_permission("Item", "create")

	kind = (kind or "Part").strip().title()
	group = LINE_GROUPS.get(kind)
	if not group:
		frappe.throw(_("A line is a part, a service or an accessory."), title=_("Which kind?"))
	if not frappe.db.exists("Item Group", group):
		frappe.throw(
			_("This site has no {0} group yet, so there is nowhere to put it. "
			  "Ask whoever sets up the catalogue.").format(group),
			title=_("Nowhere to file it"),
		)

	from a3_retail.api.stock import _hsn
	from a3_retail.api.stock_control import create_item

	is_service = kind == "Service"
	return create_item({
		"item_name": (item_name or "").strip(),
		"item_group": group,
		"hsn_code": _hsn(hsn_code) or "",
		# A flex or a folder is bought by make, and a part with no make on it
		# cannot be found again by anyone looking for that model's spares.
		"brand": (brand or "").strip(),
		"uom": "Nos",
		# A charge is work, not a thing on a shelf.
		"is_service": 1 if is_service else 0,
		"selling_rate": flt(rate),
		"opening_qty": 0,
	}) | {"kind": kind, "rate": flt(rate), "is_stock_item": 0 if is_service else 1}


@frappe.whitelist()
def line_item_defaults() -> dict:
	"""What the new-line form offers, and whether it may be used at all."""
	_me()
	return {
		"can_create": bool(frappe.has_permission("Item", "create")),
		"kinds": [k for k, g in LINE_GROUPS.items() if frappe.db.exists("Item Group", g)],
		"needs_hsn": bool(frappe.db.get_single_value("GST Settings", "validate_hsn_code")),
	}


def _received_on(given) -> "datetime":
	"""When the device actually came in.

	A repair booked days after it was taken in is ordinary: the counter was
	busy, the shop was shut, somebody wrote it in a book first. So the day can
	be named, and the time of day is kept when today is the day — a card booked
	this morning and one booked this afternoon are not the same card in a
	queue sorted by arrival.
	"""
	now = frappe.utils.now_datetime()
	if not given:
		return now

	when = frappe.utils.get_datetime(given)
	if when > now:
		frappe.throw(_("A device cannot have been booked in on a day that has "
		               "not happened."), title=_("Date"))
	# A bare date arrives at midnight, which would put every back-dated card
	# ahead of everything else that day. Dated today, it means now.
	if when.date() == now.date() and (when.hour, when.minute) == (0, 0):
		return now
	return when


@frappe.whitelist()
def save_booking(payload) -> dict:
	"""Book the device in. One call, the way a counter works (scope 3.9)."""
	from a3_retail.api import parse_payload
	from a3_retail.api.customer import get_or_create

	employee = _me()
	require_permission("Service Job Card", "create")
	data = parse_payload(payload)

	if not (data.get("complaint_description") or "").strip():
		frappe.throw(_("Write down what the customer says is wrong."),
		             title=_("Complaint needed"))

	customer = data.get("customer")
	if not customer:
		if not data.get("mobile_no"):
			frappe.throw(_("A repair needs a customer to call back."), title=_("Customer needed"))
		customer = get_or_create(
			mobile_no=data.get("mobile_no"),
			customer_name=data.get("customer_name"),
			branch=employee.branch,
		)["name"]

	if not data.get("device_model"):
		frappe.throw(_("Pick the model of the device before booking it in."),
		             title=_("Model needed"))

	# The service bill is made of the name, the number and the place — a bill
	# missing any of them is one nobody can act on a month later, which is
	# exactly when an uncollected phone becomes somebody's problem.
	place = (data.get("place") or "").strip()
	if not place:
		frappe.throw(_("Where is the customer from? The service bill asks for a place."),
		             title=_("Place needed"))

	# Everything below answers a counter's question with the answer, not with a
	# rule number: what is wrong, and what to do about it.
	_check_not_already_booked(data, employee.branch)
	_check_lines(data.get("items") or [])
	_check_discount(data)
	_check_promise(data)
	_check_technician(data, employee.branch)
	_check_frp_needs_imei(data)

	doc = frappe.new_doc("Service Job Card")
	doc.branch = employee.branch
	doc.customer = customer
	if doc.meta.has_field("place"):
		doc.place = place
	doc.device_type = data.get("device_type") or "Mobile"
	doc.brand = data.get("brand")
	doc.device_model = data.get("device_model")
	doc.imei_1 = data.get("imei_1")
	doc.imei_override = cint(data.get("imei_unreadable"))
	doc.serial_no = data.get("serial_no")
	doc.device_purchase_date = data.get("purchase_date") or None
	doc.warranty_type = data.get("warranty_type") or "Out of Warranty"
	doc.warranty_expiry_date = data.get("warranty_expiry_date") or None
	doc.warranty_registration = data.get("warranty_registration")
	doc.complaint_description = data.get("complaint_description")
	doc.repair_category = CATEGORY_BY_KEY.get(data.get("service_type"), data.get("repair_category"))
	doc.priority = data.get("priority") or "Normal"
	doc.lead_source = data.get("lead_source") or "Walk-in"
	doc.received_on = _received_on(data.get("received_on"))
	# What the customer was quoted before anybody opened the device. It is a
	# promise, not a price: the moment real parts and labour are costed, those
	# are what the bill is made of.
	doc.estimate_amount = flt(data.get("estimate_amount"))
	doc.received_by = employee.name
	doc.assigned_technician = data.get("technician") or None
	doc.estimated_delivery_date = _promised(data.get("expected_delivery"))
	doc.data_backup_required = cint(data.get("data_backup_required"))
	doc.data_loss_consent = cint(data.get("data_loss_consent"))
	# The counter's note about the device doubles as its description when there is
	# no IMEI to identify it by.
	doc.physical_condition = data.get("device_condition") or data.get("notes")
	# How the phone is locked, as the counter recorded it — "PIN: 4417",
	# "Pattern: 1-2-3-6-9". The field is encrypted, so it is written here and
	# read back through get_password for the bench.
	doc.device_password = (data.get("device_password") or "").strip() or None

	# The tray is recorded and nothing more. It used to be ticked the other way
	# round — "received" — and ticking it put SIM Tray on the accessory
	# checklist, which delivery then refused to complete until the tray was
	# handed back. The counter asked for the opposite question and for it to
	# drive nothing, so the checklist is left alone: this is a note for the
	# bench, not a gate.
	doc.sim_tray_not_received = cint(data.get("sim_tray_not_received"))
	doc.customer_signature = data.get("signature")

	for index, photo in enumerate((data.get("photos") or [])[:4], start=1):
		doc.set(f"device_photo_{index}", photo)
	doc.is_chargeable = 1

	for issue in data.get("issues") or []:
		doc.append("reported_issues", {"issue_type": issue})

	for accessory in data.get("accessories") or []:
		doc.append("device_condition_checklist",
		           {"accessory": accessory, "received": 1, "condition": "Good"})

	_add_lines(doc, data.get("items") or [])
	doc.discount_amount = flt(data.get("discount_amount"))
	doc.discount_reason = (data.get("discount_reason") or "").strip() or None

	doc.insert()
	doc.submit()

	result = {
		"job_card": doc.name,
		"status": doc.status,
		"customer": customer,
		"customer_name": doc.customer_name,
		"grand_total": flt(doc.grand_total),
		"customer_payable": flt(doc.customer_payable),
		"warranty_borne": flt(doc.warranty_borne_amount),
		"warranty_type": doc.warranty_type,
		"promised": str(doc.estimated_delivery_date or ""),
		"print_url": estimate_url(doc.name),
		"label_url": label_url(doc.name),
	}

	advance = flt(data.get("advance_amount"))
	if advance > 0:
		from a3_retail.api.service import take_advance

		_check_advance(advance, doc)
		taken = take_advance(doc.name, advance, data.get("advance_mode") or "Cash")
		result["payment_entry"] = taken.get("payment_entry")
		result["advance"] = flt(taken.get("advance_amount"))
		result["balance"] = max(flt(doc.customer_payable) - result["advance"], 0)
	else:
		result["advance"] = 0.0
		result["balance"] = flt(doc.customer_payable)

	return result


# ---------------------------------------------------------------------------
# What the counter is told before a booking is written
#
# Each of these answers in the words the person at the desk would use, names the
# thing that is wrong, and — where there is one — says what to do instead. A
# counter cannot act on "ValidationError", and should never have to.
# ---------------------------------------------------------------------------
def _check_not_already_booked(data: dict, branch: str):
	"""The same handset, already on the bench, booked in twice by mistake."""
	from a3_retail.a3_retail_service.doctype.service_job_card import state as st

	imei = (data.get("imei_1") or "").strip()
	serial = (data.get("serial_no") or "").strip()
	if not imei and not serial:
		return

	filters = {"branch": branch, "docstatus": 1, "status": ["in", list(st.OPEN_STATUSES)]}
	filters["imei_1" if imei else "serial_no"] = imei or serial

	open_card = frappe.db.get_value(
		"Service Job Card", filters, ["name", "status", "customer_name"], as_dict=True)
	if not open_card:
		return

	frappe.throw(
		_("This device is already booked in on {0} ({1}, {2}), so it is not booked in "
		  "twice. Open that job card to add to it, or hand this one back first.").format(
			open_card.name, _(open_card.status), open_card.customer_name),
		title=_("Already on the bench"),
	)


# A Google account lock is undone through the manufacturer, and every one of
# them is asked for by IMEI. Taken in without it, the device sits on the bench
# until somebody finds the box — which is the one place the number is still
# readable once the phone will not unlock.
FRP_WORDS = ("frp", "google lock", "google account lock", "factory reset protection")


def _check_frp_needs_imei(data: dict):
	"""An FRP lock cannot be worked on without the device's number."""
	if (data.get("imei_1") or "").strip() or (data.get("serial_no") or "").strip():
		return

	said = " ".join(str(data.get(field) or "") for field in
	                ("complaint_description", "issue_name", "repair_category")).lower()
	said += " " + " ".join(str(i) for i in (data.get("issues") or [])).lower()
	# The picked problem is a document name; what it is called is on the record.
	for issue in data.get("issues") or []:
		said += " " + str(frappe.db.get_value("Service Issue Type", issue, "issue_name")
		                  or "").lower()

	if not any(word in said for word in FRP_WORDS):
		return

	frappe.throw(
		_("An FRP lock is cleared through the maker, and they ask for the IMEI. Scan "
		  "it or read it off the box \u2014 a locked phone will not show it on screen, "
		  "and without it the device cannot be sent on."),
		title=_("IMEI needed for an FRP lock"),
	)


def _check_lines(items: list[dict]):
	"""A line the counter typed that would have vanished on save."""
	for index, line in enumerate(items, start=1):
		item_code = (line.get("item_code") or "").strip()
		if not item_code:
			frappe.throw(
				_("Line {0} has no part or service picked. Pick one from the list, or take "
				  "the line off the repair.").format(index),
				title=_("An empty line"),
			)
		if not frappe.db.exists("Item", item_code):
			frappe.throw(
				_("{0} is not in the catalogue any more, so line {1} cannot be charged. "
				  "Take it off and pick a part that is still stocked.").format(item_code, index),
				title=_("No such part"),
			)
		if flt(line.get("qty")) < 0 or flt(line.get("rate")) < 0:
			frappe.throw(
				_("Line {0} has a quantity or a rate below zero.").format(index),
				title=_("Check that line"),
			)


def _check_discount(data: dict):
	"""A discount without a reason is refused by the job card — say so here."""
	if flt(data.get("discount_amount")) <= 0:
		return
	if (data.get("discount_reason") or "").strip():
		return

	frappe.throw(
		_("Say why the {0} discount is being given — the reason is printed on the job "
		  "card and a manager reads it later.").format(
			frappe.utils.fmt_money(flt(data["discount_amount"]), currency="INR")),
		title=_("The discount needs a reason"),
	)


def _check_promise(data: dict):
	"""A promise the shop has already missed before the customer leaves."""
	promised = _promised(data.get("expected_delivery"))
	if not promised:
		return

	# A card written up from the day book is dated when the device came in, and
	# the promise that went with it belongs to that week, not to this one. So the
	# promise is measured against the day the device arrived: before that it is
	# impossible, after it, it is simply history the counter is recording.
	# The date is the promise; a booking taken at seven in the evening for "today"
	# is a promise for today, not a broken one.
	arrived = getdate(_received_on(data.get("received_on")))
	floor = min(arrived, getdate(nowdate()))
	if getdate(promised) >= floor:
		return

	frappe.throw(
		_("The delivery date on this booking, {0}, is before the device came in on {1}. "
		  "Pick that day or one after it.").format(
			frappe.utils.format_datetime(promised, "d MMM yyyy"),
			frappe.utils.format_datetime(arrived, "d MMM yyyy")),
		title=_("Before the device arrived"),
	)


def _check_technician(data: dict, branch: str):
	"""A technician picked from another branch's bench."""
	technician = data.get("technician")
	if not technician:
		return

	row = frappe.db.get_value(
		"Employee", technician, ["employee_name", "branch", "status"], as_dict=True)
	if not row:
		frappe.throw(_("That technician is not on the staff list any more."),
		             title=_("No such technician"))
	if row.branch and row.branch != branch:
		frappe.throw(
			_("{0} works at {1}, not here. Pick a technician from this branch, or leave it "
			  "unassigned.").format(row.employee_name, row.branch),
			title=_("Not this branch's technician"),
		)


def _check_advance(advance: float, doc):
	"""Money taken over the counter that is more than the repair will come to."""
	payable = flt(doc.customer_payable)
	if payable <= 0 or advance <= payable + 0.005:
		return

	frappe.throw(
		_("The customer is handing over {0}, but this repair only comes to {1}. Take the "
		  "smaller amount, or add the rest of the work to the job card first.").format(
			frappe.utils.fmt_money(advance, currency="INR"),
			frappe.utils.fmt_money(payable, currency="INR")),
		title=_("More than the repair costs"),
	)


def _add_lines(doc, items: list[dict]):
	"""Split what the counter typed into the parts table and the labour table."""
	for line in items:
		item_code = line.get("item_code")
		if not item_code:
			continue
		qty = flt(line.get("qty")) or 1
		rate = flt(line.get("rate"))
		table = LINE_TYPES.get(line.get("kind") or "Part", "parts")

		if table == "labour":
			doc.append("labour", {
				"service_item": item_code,
				"description": line.get("item_name"),
				"technician": line.get("technician") or doc.assigned_technician,
				"qty": qty,
				"rate": rate,
			})
		else:
			doc.append("parts", {
				"item_code": item_code,
				"item_name": line.get("item_name"),
				"qty": qty,
				"rate": rate,
			})


def _promised(value) -> str | None:
	"""A promised date from the counter is a promise for the end of that day."""
	if not value:
		return None
	value = str(value)
	return value if " " in value else f"{value} 18:00:00"


# ---------------------------------------------------------------------------
# The rest of the counter's day
# ---------------------------------------------------------------------------
@frappe.whitelist()
def booking(job_card: str) -> dict:
	"""Reload a card into the screen — for the Invoice and Delivery steps."""
	employee = _me()
	require_permission("Service Job Card", "read")

	doc = frappe.get_doc("Service Job Card", job_card)
	if doc.branch != employee.branch:
		frappe.throw(_("That job card belongs to another branch."), title=_("Not this branch"))

	return {
		"known": True,
		"job_card": doc.name,
		"status": doc.status,
		"customer": doc.customer,
		"customer_name": doc.customer_name,
		"mobile_no": doc.customer_mobile,
		"device_name": frappe.db.get_value("Device Model", doc.device_model, "model_name")
		or doc.device_model,
		"device_model": doc.device_model,
		"brand": doc.brand,
		"device_type": doc.device_type,
		"imei_1": doc.imei_1,
		"serial_no": doc.serial_no,
		"purchase_date": str(doc.device_purchase_date or ""),
		"warranty_type": doc.warranty_type,
		"complaint_description": doc.complaint_description,
		"priority": doc.priority,
		"technician": doc.assigned_technician,
		"promised": str(doc.estimated_delivery_date or ""),
		"estimate_amount": flt(doc.estimate_amount),
		"grand_total": flt(doc.grand_total),
		"advance": flt(doc.advance_amount),
		"balance": flt(doc.outstanding_amount or doc.customer_payable),
		"sales_invoice": doc.sales_invoice,
		"items": _lines_of(doc),
		"print_url": estimate_url(doc.name),
		"label_url": label_url(doc.name),
	}


def _lines_of(doc) -> list[dict]:
	lines = []
	for row in doc.get("parts") or []:
		lines.append({"item_code": row.item_code, "item_name": row.item_name,
		              "kind": "Part", "qty": flt(row.qty), "rate": flt(row.rate),
		              "hsn": frappe.db.get_value("Item", row.item_code, "gst_hsn_code")})
	for row in doc.get("labour") or []:
		lines.append({"item_code": row.service_item, "item_name": row.description,
		              "kind": "Service", "qty": flt(row.qty) or 1, "rate": flt(row.rate),
		              "hsn": frappe.db.get_value("Item", row.service_item, "gst_hsn_code")})
	return lines


@frappe.whitelist()
def recent_bookings(limit: int = 10) -> list[dict]:
	"""What this counter booked in today, for the Recent list."""
	employee = _me()
	require_permission("Service Job Card", "read")
	return frappe.get_all(
		"Service Job Card",
		filters={"branch": employee.branch, "docstatus": ["<", 2]},
		fields=["name", "customer_name", "device_model", "status", "grand_total", "received_on"],
		order_by="received_on desc",
		limit=cint(limit) or 10,
	)


@frappe.whitelist()
def generate_invoice(job_card: str) -> dict:
	"""Bill the repair. The service module owns the accounting."""
	from a3_retail.api.service import create_sales_invoice

	_me()
	booking(job_card)  # branch guard
	result = create_sales_invoice(job_card)
	result["print_url"] = _invoice_url(result["sales_invoice"])
	return result


@frappe.whitelist()
def mark_delivered(job_card: str, otp: str, receiver: str | None = None) -> dict:
	"""Hand the device back. The OTP is the customer's signature."""
	from a3_retail.api.service import deliver_job_card

	_me()
	booking(job_card)
	return deliver_job_card(job_card, otp=otp, receiver=receiver)


@frappe.whitelist()
def resend_otp(job_card: str) -> dict:
	from a3_retail.api.service import resend_delivery_otp

	_me()
	booking(job_card)
	return resend_delivery_otp(job_card)


@frappe.whitelist()
def notify(job_card: str, channel: str = "WhatsApp") -> dict:
	"""Tell the customer where their repair stands, on the channel they use."""
	_me()
	card = booking(job_card)

	from a3_retail.communication import engine

	doc = frappe.get_doc("Service Job Card", job_card)
	template = TEMPLATE_BY_STATUS.get(doc.status, "job_card_created")

	if channel == "Email":
		sent = _email_update(doc, card)
	else:
		# SMS rides the same log and the same compliance checks as WhatsApp —
		# the provider decides which wire it goes out on.
		sent = engine.notify(template, doc=doc, to_number=card.get("mobile_no"),
		                     stream="Service")

	return {"sent": bool(sent), "channel": channel, "template": template}


def _email_update(doc, card: dict) -> bool:
	"""The same update, for a customer who reads email."""
	recipient = doc.customer_email or frappe.db.get_value("Customer", doc.customer, "email_id")
	if not recipient:
		frappe.throw(_("This customer has no email address on file."), title=_("No email"))

	company = frappe.db.get_single_value("Global Defaults", "default_company") or "A3 Retail"
	frappe.sendmail(
		recipients=[recipient],
		subject=_("{0} — job card {1} is {2}").format(company, doc.name, doc.status),
		message=frappe.render_template(
			"<p>{{ _('Dear') }} {{ name }},</p>"
			"<p>{{ _('Your') }} {{ device }} ({{ imei }}) {{ _('is currently') }} "
			"<b>{{ status }}</b>.</p>"
			"<p>{{ _('Job card') }}: {{ card }}<br>{{ _('Promised') }}: {{ promised }}</p>"
			"<p>{{ company }}</p>",
			{"name": doc.customer_name, "device": card.get("device_name") or doc.device_model,
			 "imei": doc.imei_1 or "", "status": doc.status, "card": doc.name,
			 "promised": card.get("promised") or "", "company": company},
		),
		reference_doctype="Service Job Card",
		reference_name=doc.name,
	)
	return True


@frappe.whitelist()
def label_url(job_card: str) -> str:
	"""The sticker that goes on the device, for the bench to scan.

	The print *view* rather than a PDF: a label goes to its own printer and
	the browser's print window is where that printer is chosen. It also means
	the label's own 50x25mm page size is honoured, which a PDF built to this
	site's A4 setting would not be.
	"""
	_me()
	return (
		"/printview?doctype=Service%20Job%20Card"
		f"&name={frappe.utils.quoted(job_card)}"
		"&format=Job%20Card%20Label&no_letterhead=1&trigger_print=1"
	)


@frappe.whitelist()
def estimate_url(job_card: str) -> str:
	"""The acknowledgement the customer walks out with."""
	_me()
	return (
		"/api/method/frappe.utils.print_format.download_pdf"
		f"?doctype=Service%20Job%20Card&name={frappe.utils.quoted(job_card)}"
		"&format=Job%20Card%20Acknowledgement&no_letterhead=0"
	)


def _invoice_url(invoice: str) -> str:
	# "Service Invoice" is what the format is actually called — `Service Tax
	# Invoice` is the template file's name, and naming that here meant every
	# repair bill printed on ERPNext's Standard format instead of the shop's.
	return (
		"/api/method/frappe.utils.print_format.download_pdf"
		f"?doctype=Sales%20Invoice&name={frappe.utils.quoted(invoice)}"
		"&format=Service%20Invoice&no_letterhead=0"
	)
