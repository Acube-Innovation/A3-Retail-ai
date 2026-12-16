# Copyright (c) 2026, Acube Innovations Pvt Ltd and contributors
# For license information, please see license.txt
"""Branch Stock Control (`/retail/stock`).

An operational layer over ERPNext, not a second stock engine. Every quantity on
this page is read from `tabBin` and the stock ledger; every action creates the
document ERPNext already expects — a Stock Request for an inter-branch move, its
own `dispatch`/`receive` for the two transfer legs, a Stock Entry for an internal
move, a Stock Reconciliation for an adjustment, a Material Request for
procurement. Nothing here writes a quantity anywhere.

The Stock Request doctype already owns the whole transfer lifecycle, so this
module calls it rather than restating it.
"""

import json

import frappe
from frappe import _
from frappe.utils import cint, flt, formatdate, getdate, nowdate

from a3_retail.api import require_permission
from a3_retail.api.staff import _me
from a3_retail.api.stock import WARRANTY_SHELVES, _may_see_valuation
from a3_retail.utils import tax

LOW_STOCK_FLOOR = 5

# Correcting a shelf by hand is head office's call. No branch — Sales,
# Accessories, Service or Distribution — adjusts its own count; it reports the
# miscount and the admin corrects it. Held by role rather than by the
# Stock Reconciliation permission, which a desk grant can widen without anyone
# meaning to open this button to every counter.
ADJUST_ROLES = {"A3 Retail Admin", "System Manager"}


def _can_adjust() -> bool:
	return bool(ADJUST_ROLES & set(frappe.get_roles()))


def _branch() -> str:
	return _me().branch


def _warehouses(branch: str) -> list[str]:
	return frappe.get_all(
		"Warehouse", filters={"custom_branch": branch, "disabled": 0}, pluck="name"
	)


def _network_warehouses() -> list[dict]:
	"""Every branch's warehouses, so a move or a request can name any of them.

	A chain this size shifts stock between shops all day, and a counter that
	could only see its own shelves had to raise a request and wait for the other
	branch to notice. The branch is carried on each row so the list reads as
	"Sales PSLA · Store" rather than a wall of similar names.
	"""
	rows = frappe.db.sql(
		"""
		select w.name, w.custom_branch as branch, w.warehouse_name
		from `tabWarehouse` w
		where ifnull(w.disabled, 0) = 0 and ifnull(w.is_group, 0) = 0
		  and ifnull(w.custom_branch, '') <> ''
		order by w.custom_branch, w.warehouse_name
		""", as_dict=True)
	return [{"warehouse": r.name, "branch": r.branch,
	         "label": f"{r.branch} · {r.warehouse_name}"} for r in rows]


def _default_warehouse(branch: str) -> str:
	"""The shelf a branch sends from, or receives into.

	The Branch Profile names it; a branch without one falls back to its own
	store, and a branch with nothing at all is named in the error rather than
	failing later with a blank field.
	"""
	profile = frappe.db.get_value("Branch Profile", {"branch": branch}, "default_warehouse")
	if profile:
		return profile

	for warehouse in _warehouses(branch):
		if "transit" not in warehouse.lower() and "damaged" not in warehouse.lower():
			return warehouse

	frappe.throw(_("{0} has no warehouse set up to send stock from.").format(branch),
	             title=_("No warehouse"))


def _profile(branch: str):
	return frappe.db.get_value(
		"Branch Profile", {"branch": branch},
		["name", "default_warehouse", "service_warehouse", "cost_center"], as_dict=True,
	) or frappe._dict()


# ---------------------------------------------------------------------------
# What the page needs before anything else
# ---------------------------------------------------------------------------
@frappe.whitelist()
def network_warehouses() -> list[dict]:
	"""Every warehouse in the chain, for a move or a request."""
	_me()
	return _network_warehouses()


@frappe.whitelist()
def bootstrap() -> dict:
	"""The branch, its warehouses, and what this person is allowed to do."""
	employee = _me()
	branch = employee.branch

	return {
		"branch": branch,
		"warehouses": _warehouses(branch),
		# A shop that is supplied rather than supplying opens Move Stock pointing
		# the way its stock actually travels. Unset for the branches that send.
		"receives_from": frappe.db.get_value(
			"Branch Profile", {"branch": branch}, "receives_stock_from"),
		"item_groups": frappe.get_all("Item Group", filters={"is_group": 0}, pluck="name",
		                              order_by="name"),
		"brands": [brand for brand in frappe.get_all("Brand", pluck="name", order_by="name")
		           if not brand.startswith("_Test")],
		"branches": frappe.get_all("Branch", filters={"name": ["!=", branch]}, pluck="name",
		                           order_by="name"),
		"can": {
			"request": bool(frappe.has_permission("Stock Request", "create")),
			"approve": bool(frappe.has_permission("Stock Request", "submit")),
			"transfer": bool(frappe.has_permission("Stock Entry", "create")),
			"adjust": _can_adjust()
			and bool(frappe.has_permission("Stock Reconciliation", "create")),
			# Goods in before the bill — a service counter signs for parts it
			# is sent long before the distributor invoices them.
			"receive": bool(frappe.has_permission("Purchase Receipt", "create")),
			"procure": bool(frappe.has_permission("Material Request", "create")),
			# The item master is shared across branches, so only the roles holding
			# Create on Item see the button at all.
			"create_item": bool(frappe.has_permission("Item", "create")),
			# What a line is worth is a manager's question, not a counter's:
			# the View button is not offered to whoever `item_card` would
			# refuse. Shown or not, the endpoint does its own check.
			"see_costs": _may_see_valuation(),
		},
		"uoms": frappe.get_all("UOM", filters={"enabled": 1}, pluck="name",
		                       order_by="name", limit_page_length=0),
		"tax_templates": tax.templates(),
		"as_of": frappe.utils.now_datetime().strftime("%H:%M"),
	}


# ---------------------------------------------------------------------------
# Live stock
# ---------------------------------------------------------------------------
def _warranty_shelf(branch: str) -> str | None:
	"""Where this branch keeps faulty goods waiting for the dealer, if it does.

	The shelf belongs to no branch, so none of the branch's sellable figures —
	here, at the POS, in the network view — ever count what is on it. Only the
	branch whose profile names it sees it, and only in the Warranty Returns view.
	"""
	return frappe.db.get_value("Branch Profile", {"branch": branch},
	                           "warranty_returns_warehouse") or None


def _stock_conditions(data: dict, branch: str) -> tuple[str, dict]:
	if data.get("view") == "warranty":
		# Faulty goods on the branch's warranty shelf, in place of its own stock;
		# a branch with no such shelf has nothing to show here.
		conditions = ["i.disabled = 0", "b.warehouse = %(shelf)s", "b.actual_qty > 0"]
		values = {"shelf": _warranty_shelf(branch) or "", "floor": LOW_STOCK_FLOOR}
	else:
		conditions = ["i.disabled = 0", "w.custom_branch = %(branch)s"]
		values = {"branch": branch, "floor": LOW_STOCK_FLOOR}

	if data.get("query"):
		# Searching stock by the handset it fits, the same as the counter does.
		from a3_retail.utils.compatibility import (barcode_clause, search_clause,
		                                           serial_clause)

		conditions.append("(i.name like %(like)s or i.item_name like %(like)s "
		                  "or i.brand like %(like)s or "
		                  + barcode_clause("i", "like") + " or "
		                  # An IMEI read off the box finds its phone here too.
		                  + serial_clause("i", "like") + " or "
		                  + search_clause("i").replace("%(query)s", "%(like)s") + ")")
		values["like"] = f"%{data['query']}%"
	if data.get("item_group"):
		conditions.append("i.item_group = %(item_group)s")
		values["item_group"] = data["item_group"]
	if data.get("brand"):
		conditions.append("i.brand = %(brand)s")
		values["brand"] = data["brand"]
	if data.get("warehouse"):
		conditions.append("b.warehouse = %(warehouse)s")
		values["warehouse"] = data["warehouse"]

	kind = data.get("kind") or "all"
	if kind == "saleable":
		conditions.append("ifnull(i.is_sales_item, 1) = 1 and i.item_group != 'Spare Parts'")
	elif kind == "parts":
		conditions.append("i.item_group = 'Spare Parts'")
	elif kind == "accessories":
		conditions.append("i.item_group = 'Accessories'")
	elif kind == "damaged":
		conditions.append("w.name like '%%Damaged%%'")

	return " and ".join(conditions), values


def _status(row) -> str:
	available = flt(row["available"])
	if available <= 0:
		return "Out of Stock" if flt(row["incoming"]) <= 0 else "Incoming"
	if available <= flt(row["reorder_level"] or LOW_STOCK_FLOOR):
		return "Low Stock"
	return "Healthy"


@frappe.whitelist()
def live_stock(filters=None, page: int = 1, page_size: int = 25) -> dict:
	"""The shelf, as ERPNext holds it: one row per item and warehouse."""
	employee = _me()
	require_permission("Item", "read")

	data = frappe.parse_json(filters) if isinstance(filters, str) else (filters or {})
	where, values = _stock_conditions(data, employee.branch)
	page = max(cint(page), 1)
	size = min(max(cint(page_size) or 25, 5), 100)
	values.update({"start": (page - 1) * size, "size": size})

	rows = frappe.db.sql(
		f"""
		select i.name as item_code, i.item_name, i.item_group, i.brand, i.image,
		       ifnull(i.has_serial_no, 0) as has_serial,
		       ifnull(i.has_batch_no, 0) as has_batch,
		       b.warehouse,
		       ifnull(b.actual_qty, 0) as actual_qty,
		       ifnull(b.reserved_qty, 0) as reserved_qty,
		       ifnull(b.actual_qty, 0) - ifnull(b.reserved_qty, 0) as available,
		       ifnull(b.ordered_qty, 0) + ifnull(b.indented_qty, 0) as incoming,
		       ifnull(b.reserved_qty_for_production, 0) as outgoing,
		       ifnull((select r.warehouse_reorder_level from `tabItem Reorder` r
		               where r.parent = i.name and r.warehouse = b.warehouse limit 1), 0)
		           as reorder_level,
		       -- The two prices the shop quotes, read the way the item card reads
		       -- them: the latest row on each side of the price list.
		       ifnull((select p.price_list_rate from `tabItem Price` p
		               where p.item_code = i.name and p.selling = 1
		               order by p.modified desc limit 1), 0) as selling_rate,
		       ifnull((select p.price_list_rate from `tabItem Price` p
		               where p.item_code = i.name and p.selling = 0
		               order by p.modified desc limit 1), 0) as purchase_rate,
		       i.stock_uom
		from `tabBin` b
		join `tabWarehouse` w on w.name = b.warehouse
		join `tabItem` i on i.name = b.item_code
		where {where}
		order by i.item_name, b.warehouse
		limit %(start)s, %(size)s
		""",
		values,
		as_dict=True,
	)

	total = frappe.db.sql(
		f"""select count(*) from `tabBin` b
		    join `tabWarehouse` w on w.name = b.warehouse
		    join `tabItem` i on i.name = b.item_code
		    where {where}""",
		values,
	)[0][0]

	warranty = data.get("view") == "warranty"
	# What a thing cost is a manager's figure, so it never leaves the server for
	# a counter login — the same gate the View button and `item_card` use.
	costs = _may_see_valuation()
	for row in rows:
		if not costs:
			row["purchase_rate"] = None
		row["status"] = "Warranty Return" if warranty else _status(row)
		row["warranty_return"] = flt(row["actual_qty"]) if warranty else 0
		row["branches"] = _branches_holding(row["item_code"], employee.branch)

	status = data.get("status") or "all"
	if status != "all" and not warranty:
		rows = [row for row in rows if row["status"] == status]

	return {
		"rows": rows, "total": total, "page": page, "page_size": size,
		"pages": max(1, -(-total // size)),
		"showing": [(page - 1) * size + 1 if total else 0, min(page * size, total)],
	}


@frappe.whitelist()
def warranty_returns() -> dict | None:
	"""How many faulty units are waiting on this branch's warranty shelf.

	None for a branch that keeps no such shelf, so the page offers no button.
	"""
	employee = _me()
	shelf = _warranty_shelf(employee.branch)
	if not shelf:
		return None
	row = frappe.db.sql(
		"""select count(*) as item_lines, ifnull(sum(actual_qty), 0) as units
		   from `tabBin` where warehouse = %s and actual_qty > 0""", shelf, as_dict=True)[0]
	return {"warehouse": shelf, "items": cint(row.item_lines), "units": flt(row.units)}


def _branches_holding(item_code: str, branch: str) -> int:
	return cint(frappe.db.sql(
		"""
		select count(distinct w.custom_branch) from `tabBin` b
		join `tabWarehouse` w on w.name = b.warehouse
		where b.item_code = %(item_code)s and b.actual_qty > 0
		  and w.custom_branch is not null and w.custom_branch != %(branch)s
		""",
		{"item_code": item_code, "branch": branch},
	)[0][0])


@frappe.whitelist()
def kpis(filters=None) -> dict:
	"""The nine cards, answering to the same filters as the table below them."""
	employee = _me()
	require_permission("Item", "read")

	data = frappe.parse_json(filters) if isinstance(filters, str) else (filters or {})
	# The cards are the branch's stock for sale, whichever view the table is in.
	data = {key: value for key, value in data.items() if key != "view"}
	where, values = _stock_conditions(data, employee.branch)

	row = frappe.db.sql(
		f"""
		-- `items` would land on the dict's own `.items` method, so it is named
		-- for what it counts instead.
		select count(distinct i.name) as item_count,
		       sum(ifnull(b.stock_value, 0)) as value,
		       sum(case when ifnull(b.actual_qty, 0) - ifnull(b.reserved_qty, 0) <= 0
		                then 1 else 0 end) as out_of_stock,
		       sum(case when ifnull(b.actual_qty, 0) - ifnull(b.reserved_qty, 0) > 0
		                 and ifnull(b.actual_qty, 0) - ifnull(b.reserved_qty, 0) <= %(floor)s
		                then 1 else 0 end) as low_stock,
		       sum(ifnull(b.reserved_qty, 0)) as reserved
		from `tabBin` b
		join `tabWarehouse` w on w.name = b.warehouse
		join `tabItem` i on i.name = b.item_code
		where {where}
		""",
		values,
		as_dict=True,
	)[0]

	branch = employee.branch
	incoming = frappe.db.count("Stock Request", {"requesting_branch": branch,
	                                             "status": ["in", ("Approved", "In Transit")],
	                                             "docstatus": 1})
	outgoing = frappe.db.count("Stock Request", {"source_branch": branch,
	                                             "status": ["in", ("Approved", "In Transit")],
	                                             "docstatus": 1})
	pending = frappe.db.count("Stock Request", {"source_branch": branch,
	                                            "status": "Pending Approval", "docstatus": 1})
	devices = frappe.db.count("Service Job Card", {
		"branch": branch, "docstatus": 1,
		"status": ["not in", ("Delivered", "Closed", "Cancelled")],
	})

	return {
		"items": {"label": _("Total Items"), "value": cint(row.item_count), "tone": "sky"},
		"value": {"label": _("Stock Value"), "value": flt(row.value), "money": True, "tone": "sky"},
		"low": {"label": _("Low Stock"), "value": cint(row.low_stock), "tone": "warn",
		        "filter": {"status": "Low Stock"}},
		"out": {"label": _("Out of Stock"), "value": cint(row.out_of_stock), "tone": "bad",
		        "filter": {"status": "Out of Stock"}},
		"reserved": {"label": _("Reserved"), "value": flt(row.reserved), "tone": "sky",
		             "tab": "reservations"},
		"incoming": {"label": _("Incoming"), "value": incoming, "tone": "good",
		             "tab": "transfers", "sub": "incoming"},
		"outgoing": {"label": _("Outgoing"), "value": outgoing, "tone": "warn",
		             "tab": "transfers", "sub": "outgoing"},
		"requests": {"label": _("Pending Requests"), "value": pending, "tone": "warn",
		             "tab": "requests"},
		"devices": {"label": _("Customer Devices"), "value": devices, "tone": "good",
		            "tab": "devices"},
	}


@frappe.whitelist()
def network(item_code: str) -> dict:
	"""Where this item is across the whole network, and where it is coming from."""
	employee = _me()
	from a3_retail.api.stock import availability_matrix

	rows = availability_matrix(item_code)
	by_branch: dict[str, dict] = {}
	for row in rows:
		branch = row.get("branch") or _("Unassigned")
		bucket = by_branch.setdefault(branch, {
			"branch": branch, "warehouse": row["warehouse"], "available": 0,
			"reserved": 0, "incoming": 0,
		})
		bucket["available"] += flt(row["available"])
		bucket["reserved"] += flt(row["reserved_qty"])
		bucket["incoming"] += flt(row.get("ordered_qty")) + flt(row.get("indented_qty"))

	for bucket in by_branch.values():
		bucket["is_mine"] = bucket["branch"] == employee.branch
		bucket["status"] = ("Available" if bucket["available"] > LOW_STOCK_FLOOR
		                    else "Low" if bucket["available"] > 0
		                    else "Incoming" if bucket["incoming"] > 0 else "Out of Stock")

	branches = sorted(by_branch.values(),
	                  key=lambda row: (not row["is_mine"], -row["available"]))
	item = frappe.db.get_value("Item", item_code, ["item_name", "item_group", "brand"],
	                           as_dict=True) or frappe._dict()

	return {
		"item_code": item_code,
		"item_name": item.item_name,
		"branch": employee.branch,
		"network_qty": sum(row["available"] for row in branches),
		"branches": branches,
		"recommendation": _recommend(branches, employee.branch),
	}


NETWORK_SERIAL_LIMIT = 1000


@frappe.whitelist()
def network_serials(item_code: str) -> dict:
	"""Every IMEI of this item on a shelf anywhere in the network.

	The same reach as `network`: a counter looking for a handset for a customer
	needs to know which unit is where, not only that one exists. The number is
	the IMEI field when it is filled, else the serial number — the rule `serials`
	follows, and on every handset received so far the serial is the IMEI.
	"""
	employee = _me()
	require_permission("Serial No", "read")

	received = ("coalesce(s.a3_received_on, date(s.creation))"
	            if frappe.db.has_column("Serial No", "a3_received_on") else "date(s.creation)")
	rows = frappe.db.sql(
		f"""
		select coalesce(nullif(s.a3_imei_1, ''), s.name) as imei,
		       nullif(s.a3_imei_2, '') as imei_2, s.name as serial_no,
		       w.custom_branch as branch, s.warehouse, {received} as received_on
		from `tabSerial No` s
		join `tabWarehouse` w on w.name = s.warehouse
		where s.item_code = %(item_code)s and s.status = 'Active' and w.disabled = 0
		  and w.name not in ({WARRANTY_SHELVES})
		order by ifnull(w.custom_branch, '') = %(branch)s desc, w.custom_branch,
		         {received}, s.creation
		limit %(limit)s
		""",
		{"item_code": item_code, "branch": employee.branch, "limit": NETWORK_SERIAL_LIMIT},
		as_dict=True,
	)
	for row in rows:
		row["branch"] = row.branch or _("Unassigned")
		row["is_mine"] = row.branch == employee.branch

	item = frappe.db.get_value("Item", item_code, ["item_name", "has_serial_no"],
	                           as_dict=True) or frappe._dict()
	return {
		"item_code": item_code,
		"item_name": item.item_name,
		"has_serial": cint(item.has_serial_no),
		"rows": rows,
		"truncated": len(rows) >= NETWORK_SERIAL_LIMIT,
	}


def _recommend(branches: list[dict], branch: str) -> str:
	"""What a person would say, looking at that table."""
	elsewhere = [row for row in branches if not row["is_mine"] and row["available"] > 0]
	if not elsewhere:
		return _("No branch has this in stock — procurement is the way to get it.")
	best = max(elsewhere, key=lambda row: row["available"])
	return _("{0} has {1} on the shelf — request from there.").format(
		best["branch"], int(best["available"]))


# ---------------------------------------------------------------------------
# The tabs
# ---------------------------------------------------------------------------
@frappe.whitelist()
def tab(name: str, sub: str = "", limit: int = 40) -> dict:
	"""Every tab answers in the same shape, so the page renders them the same way."""
	employee = _me()
	branch = employee.branch
	limit = min(cint(limit) or 40, 200)

	if name == "overview":
		return {"panels": _overview(branch)}
	if name == "purchases":
		return {"rows": _purchases(branch, limit)}
	if name == "requests":
		return {"rows": _requests(branch, limit), "inbox": _inbox(branch)}
	if name == "transfers":
		return {"rows": _transfers(branch, sub or "incoming", limit)}
	if name == "receipts":
		return {"rows": _receipts(branch, limit)}
	if name == "movements":
		return {"rows": _movements(branch, limit)}
	if name == "adjustments":
		return {"rows": _adjustments(branch, limit)}
	if name == "reservations":
		return {"rows": _reservations(branch, limit)}
	if name == "service":
		return {"rows": _service_stock(branch, limit), "cards": _service_cards(branch)}
	if name == "devices":
		return {"rows": _customer_devices(branch, limit), "cards": _device_cards(branch)}
	return {"rows": []}


def _overview(branch: str) -> list[dict]:
	warehouses = _warehouses(branch)
	if not warehouses:
		return []

	low = frappe.db.sql(
		"""
		select i.item_name as title, b.warehouse as sub,
		       ifnull(b.actual_qty, 0) - ifnull(b.reserved_qty, 0) as value
		from `tabBin` b join `tabItem` i on i.name = b.item_code
		where b.warehouse in %(warehouses)s
		  and ifnull(b.actual_qty, 0) - ifnull(b.reserved_qty, 0) <= %(floor)s
		order by value limit 8
		""",
		{"warehouses": warehouses, "floor": LOW_STOCK_FLOOR},
		as_dict=True,
	)

	received = [
		{"title": row.name, "sub": f"{row.source_branch} → {row.requesting_branch}",
		 "value": str(row.received_on or "")[:16]}
		for row in frappe.get_all(
			"Stock Request", filters={"requesting_branch": branch, "status": "Received"},
			fields=["name", "source_branch", "requesting_branch", "received_on"],
			order_by="received_on desc", limit=5)
	]
	sent = [
		{"title": row.name, "sub": f"{row.source_branch} → {row.requesting_branch}",
		 "value": row.status}
		for row in frappe.get_all(
			"Stock Request", filters={"source_branch": branch, "docstatus": 1},
			fields=["name", "source_branch", "requesting_branch", "status"],
			order_by="modified desc", limit=5)
	]

	return [
		{"title": _("Low and out of stock"), "rows": [
			{"title": row.title, "sub": row.sub, "value": f"{flt(row.value):g}"} for row in low]},
		{"title": _("Recently received"), "rows": received},
		{"title": _("Recently sent"), "rows": sent},
	]


def _purchases(branch: str, limit: int) -> list[dict]:
	if not frappe.has_permission("Purchase Order", "read"):
		return []
	warehouses = _warehouses(branch)
	if not warehouses:
		return []

	return [
		{"name": row.name, "party": row.supplier, "date": str(row.transaction_date),
		 "items": row.items, "amount": flt(row.grand_total),
		 "expected": str(row.schedule_date or ""), "status": row.status}
		for row in frappe.db.sql(
			"""
			select po.name, po.supplier, po.transaction_date, po.grand_total, po.schedule_date,
			       po.status, (select count(*) from `tabPurchase Order Item` it
			                   where it.parent = po.name) as items
			from `tabPurchase Order` po
			where po.docstatus < 2 and exists (
				select 1 from `tabPurchase Order Item` it
				where it.parent = po.name and it.warehouse in %(warehouses)s)
			order by po.transaction_date desc limit %(limit)s
			""",
			{"warehouses": warehouses, "limit": limit}, as_dict=True)
	]


def _requests(branch: str, limit: int) -> list[dict]:
	return [
		{"name": row.name, "date": str(row.request_date or "")[:10], "party": row.source_branch,
		 "items": row.items, "priority": row.priority, "required": str(row.required_by or ""),
		 "status": row.status, "docstatus": row.docstatus}
		for row in frappe.db.sql(
			"""
			select sr.name, sr.request_date, sr.source_branch, sr.priority, sr.required_by,
			       sr.status, sr.docstatus,
			       (select count(*) from `tabStock Request Item` it where it.parent = sr.name) items
			from `tabStock Request` sr
			where sr.requesting_branch = %(branch)s and sr.docstatus < 2
			order by sr.request_date desc limit %(limit)s
			""",
			{"branch": branch, "limit": limit}, as_dict=True)
	]


def _inbox(branch: str) -> list[dict]:
	"""Requests other branches have put to this one, waiting for an answer."""
	return [
		{"name": row.name, "party": row.requesting_branch, "priority": row.priority,
		 "date": str(row.request_date or "")[:10], "items": _request_items(row.name),
		 "status": row.status}
		for row in frappe.get_all(
			"Stock Request",
			filters={"source_branch": branch, "status": "Pending Approval", "docstatus": 1},
			fields=["name", "requesting_branch", "priority", "request_date", "status"],
			order_by="request_date")
	]


def _request_items(request: str) -> list[dict]:
	rows = frappe.get_all(
		"Stock Request Item", filters={"parent": request},
		fields=["item_code", "item_name", "qty", "rate", "serial_no"], order_by="idx",
	)
	for row in rows:
		row["available"] = _available(row["item_code"], _source_warehouse(request))
	return rows


def _source_warehouse(request: str) -> str | None:
	return frappe.db.get_value("Stock Request", request, "source_warehouse")


def _available(item_code: str, warehouse: str | None) -> float:
	if not warehouse:
		return 0.0
	row = frappe.db.get_value("Bin", {"item_code": item_code, "warehouse": warehouse},
	                          ["actual_qty", "reserved_qty"], as_dict=True)
	return flt(row.actual_qty) - flt(row.reserved_qty) if row else 0.0


def _transfers(branch: str, direction: str, limit: int) -> list[dict]:
	field = "requesting_branch" if direction == "incoming" else "source_branch"
	return [
		{"name": row.name, "date": str(row.request_date or "")[:10],
		 "from": row.source_branch, "to": row.requesting_branch,
		 "items": row.items, "qty": flt(row.qty), "status": row.status,
		 "expected": str(row.required_by or ""),
		 "dispatched": str(row.dispatched_on or "")[:16],
		 "received": str(row.received_on or "")[:16]}
		for row in frappe.db.sql(
			f"""
			select sr.name, sr.request_date, sr.source_branch, sr.requesting_branch, sr.status,
			       sr.required_by, sr.dispatched_on, sr.received_on,
			       (select count(*) from `tabStock Request Item` it where it.parent = sr.name) items,
			       (select ifnull(sum(it.qty), 0) from `tabStock Request Item` it
			        where it.parent = sr.name) qty
			from `tabStock Request` sr
			where sr.{field} = %(branch)s and sr.docstatus = 1
			  and sr.status in ('Approved', 'In Transit', 'Received', 'Partially Received')
			order by sr.request_date desc limit %(limit)s
			""",
			{"branch": branch, "limit": limit}, as_dict=True)
	]


def _receipts(branch: str, limit: int) -> list[dict]:
	"""Transfers on their way here that nobody has acknowledged yet."""
	return [
		{"name": row.name, "party": row.source_branch, "date": str(row.dispatched_on or "")[:16],
		 "items": _request_items(row.name), "status": row.status,
		 "outward": row.outward_stock_entry}
		for row in frappe.get_all(
			"Stock Request",
			filters={"requesting_branch": branch, "status": "In Transit", "docstatus": 1},
			fields=["name", "source_branch", "dispatched_on", "status", "outward_stock_entry"],
			order_by="dispatched_on")
	]


def _movements(branch: str, limit: int) -> list[dict]:
	warehouses = _warehouses(branch)
	if not warehouses:
		return []

	return [
		{"date": str(row.posting_date), "kind": row.voucher_type, "reference": row.voucher_no,
		 "item": row.item_code, "warehouse": row.warehouse, "qty": flt(row.actual_qty),
		 "serial": (row.serial_no or "").split("\n")[0], "user": row.owner,
		 "status": _("In") if flt(row.actual_qty) > 0 else _("Out")}
		for row in frappe.db.sql(
			"""
			select sle.posting_date, sle.voucher_type, sle.voucher_no, sle.item_code,
			       sle.warehouse, sle.actual_qty, sle.serial_no, sle.owner
			from `tabStock Ledger Entry` sle
			where sle.warehouse in %(warehouses)s and sle.is_cancelled = 0
			order by sle.posting_date desc, sle.creation desc limit %(limit)s
			""",
			{"warehouses": warehouses, "limit": limit}, as_dict=True)
	]


def _adjustments(branch: str, limit: int) -> list[dict]:
	if not frappe.has_permission("Stock Reconciliation", "read"):
		return []
	warehouses = _warehouses(branch)
	if not warehouses:
		return []

	# Counts put aside half-finished sit above the posted ones: they are the
	# only rows on this list that somebody still has to do something about.
	held = [
		{"name": row.name, "date": str(row.counted_on), "warehouse": row.warehouse,
		 "reason": row.reason or row.kind, "items": len(json.loads(row.lines or "[]")),
		 "amount": 0, "user": row.owner, "status": _("Held"), "held": row.name}
		for row in frappe.get_all(
			"Stock Count Draft",
			filters={"status": "Open", "warehouse": ["in", warehouses]},
			fields=["name", "counted_on", "warehouse", "reason", "kind", "lines", "owner"],
			order_by="modified desc", limit_page_length=limit)
	]

	return held + [
		{"name": row.name, "date": str(row.posting_date), "warehouse": row.set_warehouse,
		 "reason": row.purpose, "items": row.items, "amount": flt(row.difference_amount),
		 "user": row.owner, "status": _("Submitted") if row.docstatus == 1 else _("Draft")}
		for row in frappe.db.sql(
			"""
			select sr.name, sr.posting_date, sr.set_warehouse, sr.purpose, sr.difference_amount,
			       sr.owner, sr.docstatus,
			       (select count(*) from `tabStock Reconciliation Item` it
			        where it.parent = sr.name) items
			from `tabStock Reconciliation` sr
			where sr.docstatus < 2 and (sr.set_warehouse in %(warehouses)s or exists (
				select 1 from `tabStock Reconciliation Item` it
				where it.parent = sr.name and it.warehouse in %(warehouses)s))
			order by sr.posting_date desc limit %(limit)s
			""",
			{"warehouses": warehouses, "limit": limit}, as_dict=True)
	]


def _reservations(branch: str, limit: int) -> list[dict]:
	warehouses = _warehouses(branch)
	if not warehouses:
		return []

	return [
		{"item": row.item_name or row.item_code, "warehouse": row.warehouse,
		 "reserved": flt(row.reserved_qty),
		 "available": flt(row.actual_qty) - flt(row.reserved_qty),
		 "status": "Reserved"}
		for row in frappe.db.sql(
			"""
			select b.item_code, i.item_name, b.warehouse, b.reserved_qty, b.actual_qty
			from `tabBin` b join `tabItem` i on i.name = b.item_code
			where b.warehouse in %(warehouses)s and ifnull(b.reserved_qty, 0) > 0
			order by b.reserved_qty desc limit %(limit)s
			""",
			{"warehouses": warehouses, "limit": limit}, as_dict=True)
	]


def _service_stock(branch: str, limit: int) -> list[dict]:
	profile = _profile(branch)
	warehouse = profile.service_warehouse or profile.default_warehouse
	if not warehouse:
		return []

	rows = frappe.db.sql(
		"""
		select i.name as item_code, i.item_name, b.warehouse,
		       ifnull(b.actual_qty, 0) - ifnull(b.reserved_qty, 0) as available,
		       ifnull(b.reserved_qty, 0) as reserved,
		       ifnull((select r.warehouse_reorder_level from `tabItem Reorder` r
		               where r.parent = i.name and r.warehouse = b.warehouse limit 1), 0)
		           as reorder_level
		from `tabBin` b join `tabItem` i on i.name = b.item_code
		where b.warehouse = %(warehouse)s and i.item_group = 'Spare Parts'
		order by available limit %(limit)s
		""",
		{"warehouse": warehouse, "limit": limit},
		as_dict=True,
	)
	for row in rows:
		row["incoming"] = 0
		row["status"] = _status(row)
	return rows


def _service_cards(branch: str) -> list[dict]:
	profile = _profile(branch)
	warehouse = profile.service_warehouse or profile.default_warehouse
	issued = flt(frappe.db.sql(
		"""select sum(abs(sle.actual_qty)) from `tabStock Ledger Entry` sle
		   where sle.warehouse = %(warehouse)s and sle.posting_date = %(today)s
		     and sle.actual_qty < 0 and sle.is_cancelled = 0""",
		{"warehouse": warehouse, "today": nowdate()},
	)[0][0]) if warehouse else 0

	parts = _service_stock(branch, 200)
	return [
		{"label": _("Service parts on the shelf"), "value": len(parts)},
		{"label": _("Below reorder level"),
		 "value": len([row for row in parts if row["status"] != "Healthy"])},
		{"label": _("Issued today"), "value": issued},
	]


def _customer_devices(branch: str, limit: int) -> list[dict]:
	return [
		{"job_card": row.name, "customer": row.customer_name, "device": row.device_model,
		 "imei": row.imei_1, "received": str(row.received_on or "")[:16],
		 "status": row.status, "promised": str(row.estimated_delivery_date or "")[:16]}
		for row in frappe.get_all(
			"Service Job Card",
			filters={"branch": branch, "docstatus": 1,
			         "status": ["not in", ("Delivered", "Closed", "Cancelled")]},
			fields=["name", "customer_name", "device_model", "imei_1", "received_on", "status",
			        "estimated_delivery_date"],
			order_by="received_on desc", limit=limit)
	]


def _device_cards(branch: str) -> list[dict]:
	base = {"branch": branch, "docstatus": 1}
	open_statuses = ("Delivered", "Closed", "Cancelled")
	return [
		{"label": _("Devices held"), "value": frappe.db.count(
			"Service Job Card", {**base, "status": ["not in", open_statuses]})},
		{"label": _("Under repair"), "value": frappe.db.count(
			"Service Job Card", {**base, "status": ["in", ("In Progress", "Under Diagnosis")]})},
		{"label": _("Ready for delivery"), "value": frappe.db.count(
			"Service Job Card", {**base, "status": "Ready for Delivery"})},
		{"label": _("Past the promised date"), "value": frappe.db.count(
			"Service Job Card", {**base, "is_delayed": 1,
			                     "status": ["not in", open_statuses]})},
	]


# ---------------------------------------------------------------------------
# Alerts and activity
# ---------------------------------------------------------------------------
@frappe.whitelist()
def alerts() -> list[dict]:
	"""What a stock desk should look at first, each one a jump into a tab."""
	employee = _me()
	branch = employee.branch
	warehouses = _warehouses(branch)
	out = []

	if warehouses:
		low, empty = frappe.db.sql(
			"""
			select sum(case when qty > 0 and qty <= %(floor)s then 1 else 0 end),
			       sum(case when qty <= 0 then 1 else 0 end)
			from (select ifnull(b.actual_qty, 0) - ifnull(b.reserved_qty, 0) qty
			      from `tabBin` b where b.warehouse in %(warehouses)s) x
			""",
			{"warehouses": warehouses, "floor": LOW_STOCK_FLOOR},
		)[0]
		if cint(low):
			out.append({"tone": "warn", "text": _("{0} items below reorder level").format(cint(low)),
			            "filter": {"status": "Low Stock"}})
		if cint(empty):
			out.append({"tone": "bad", "text": _("{0} items out of stock").format(cint(empty)),
			            "filter": {"status": "Out of Stock"}})

	awaiting = frappe.db.count("Stock Request", {"requesting_branch": branch,
	                                             "status": "In Transit", "docstatus": 1})
	if awaiting:
		out.append({"tone": "sky", "text": _("{0} transfers awaiting receipt").format(awaiting),
		            "tab": "receipts"})

	approvals = frappe.db.count("Stock Request", {"source_branch": branch,
	                                              "status": "Pending Approval", "docstatus": 1})
	if approvals:
		out.append({"tone": "warn", "text": _("{0} requests awaiting your approval").format(approvals),
		            "tab": "requests"})

	overdue = frappe.db.count("Service Job Card", {
		"branch": branch, "docstatus": 1, "is_delayed": 1,
		"status": ["not in", ("Delivered", "Closed", "Cancelled")]})
	if overdue:
		out.append({"tone": "bad", "text": _("{0} customer devices past their promised date")
		            .format(overdue), "tab": "devices"})

	return out


@frappe.whitelist()
def activity(limit: int = 12) -> list[dict]:
	"""What happened on this branch's shelves, most recent first."""
	employee = _me()
	warehouses = _warehouses(employee.branch)
	if not warehouses:
		return []

	return [
		{"at": str(row.creation)[11:16], "date": str(row.posting_date),
		 "kind": row.voucher_type, "reference": row.voucher_no,
		 "text": _("{0} × {1} · {2}").format(
			 f"{flt(row.qty):g}", row.item_code, row.warehouse)}
		for row in frappe.db.sql(
			"""
			select sle.voucher_type, sle.voucher_no, sle.item_code, sle.warehouse,
			       sum(sle.actual_qty) qty, max(sle.creation) creation, max(sle.posting_date) posting_date
			from `tabStock Ledger Entry` sle
			where sle.warehouse in %(warehouses)s and sle.is_cancelled = 0
			group by sle.voucher_no, sle.item_code, sle.warehouse, sle.voucher_type
			order by creation desc limit %(limit)s
			""",
			{"warehouses": warehouses, "limit": cint(limit) or 12}, as_dict=True)
	]


# ---------------------------------------------------------------------------
# Actions — every one of them writes an ERPNext document
# ---------------------------------------------------------------------------
@frappe.whitelist()
def create_request(payload) -> dict:
	"""Ask another branch for stock. One Stock Request, the doctype's own rules."""
	employee = _me()
	require_permission("Stock Request", "create")

	data = frappe.parse_json(payload) if isinstance(payload, str) else (payload or {})
	items = [row for row in (data.get("items") or []) if row.get("item_code")
	         and flt(row.get("qty")) > 0]
	if not items:
		frappe.throw(_("Add at least one item to the request."))
	if not data.get("source_branch"):
		frappe.throw(_("Say which branch the stock should come from."))

	doc = frappe.new_doc("Stock Request")
	doc.requesting_branch = employee.branch
	doc.source_branch = data["source_branch"]
	doc.source_warehouse = data.get("source_warehouse") or _default_warehouse(data["source_branch"])
	doc.requesting_warehouse = data.get("warehouse") or _default_warehouse(employee.branch)
	doc.request_date = frappe.utils.now_datetime()
	doc.required_by = data.get("required_by") or None
	doc.priority = data.get("priority") or "Normal"
	doc.purpose = data.get("purpose") or "Stock Balancing"
	doc.reference_job_card = data.get("job_card") or None

	for row in items:
		doc.append("items", {
			"item_code": row["item_code"],
			"qty": flt(row["qty"]),
			"serial_no": row.get("serial_no"),
		})

	# The role check above is the gate. The document is written with permissions
	# bypassed for the same reason the counters do it: a Stock Request touches
	# warehouses and cost centers that shop-floor staff hold User Permissions on
	# but cannot open (scope 11.1, 6.1). Every rule on the doctype still runs.
	doc.flags.ignore_permissions = True
	doc.insert(ignore_permissions=True)
	doc.submit()

	return {"request": doc.name, "status": doc.status,
	        "print_url": print_url("Stock Request", doc.name)}


@frappe.whitelist()
def approve_request(request: str, qty_by_item=None) -> dict:
	"""Say yes to another branch — in full, or for what can actually be spared."""
	_me()
	require_permission("Stock Request", "submit")

	doc = _own_request(request, "source_branch")
	changes = frappe.parse_json(qty_by_item) if isinstance(qty_by_item, str) else (qty_by_item or {})

	if changes:
		for row in doc.get("items") or []:
			if row.item_code in changes:
				wanted = flt(changes[row.item_code])
				if wanted <= 0:
					frappe.throw(_("A quantity of zero is a rejection, not an approval."))
				row.db_set("qty", wanted, update_modified=False)

	doc.reload()
	doc.approve()
	return {"request": doc.name, "status": doc.status}


@frappe.whitelist()
def reject_request(request: str, reason: str) -> dict:
	_me()
	require_permission("Stock Request", "submit")
	if not (reason or "").strip():
		frappe.throw(_("Say why, so the branch that asked knows what to do next."))

	doc = _own_request(request, "source_branch")
	doc.reject(reason.strip())
	return {"request": doc.name, "status": doc.status}


@frappe.whitelist()
def dispatch_request(request: str) -> dict:
	"""Send it: source shelf → goods in transit, as a real Stock Entry."""
	_me()
	require_permission("Stock Entry", "create")

	doc = _own_request(request, "source_branch")
	entry = doc.dispatch()
	doc.reload()
	return {"request": doc.name, "status": doc.status, "stock_entry": entry,
	        "print_url": print_url("Stock Entry", entry)}


@frappe.whitelist()
def receive_request(request: str, received=None, reason: str | None = None) -> dict:
	"""Acknowledge what arrived: transit → this branch's shelf.

	A short delivery is a fact, not a formatting problem — it has to be written
	down and explained before the stock is taken in.
	"""
	_me()
	require_permission("Stock Entry", "create")

	doc = _own_request(request, "requesting_branch")
	counted = frappe.parse_json(received) if isinstance(received, str) else (received or {})

	short = []
	for row in doc.get("items") or []:
		if row.item_code not in counted:
			continue
		actual = flt(counted[row.item_code])
		if actual > flt(row.qty) + 0.0001:
			frappe.throw(_("{0}: {1} were sent, so {2} cannot have arrived.").format(
				row.item_code, f"{flt(row.qty):g}", f"{actual:g}"))
		if actual < flt(row.qty) - 0.0001:
			short.append(f"{row.item_code} {actual:g}/{flt(row.qty):g}")
			row.db_set("qty", actual, update_modified=False)

	if short and not (reason or "").strip():
		frappe.throw(
			_("Received quantity differs from what was sent ({0}). Write down why.").format(
				", ".join(short)),
			title=_("Short delivery"),
		)

	doc.reload()
	entry = doc.receive()
	if short:
		doc.add_comment("Comment", _("Short receipt: {0}. {1}").format(", ".join(short), reason))

	doc.reload()
	return {"request": doc.name, "status": doc.status, "stock_entry": entry,
	        "short": short, "print_url": print_url("Stock Entry", entry)}


def _own_request(request: str, field: str):
	employee = _me()
	doc = frappe.get_doc("Stock Request", request)
	if doc.get(field) != employee.branch:
		frappe.throw(_("{0} is not this branch's request to handle.").format(request),
		             title=_("Not this branch"))
	return doc


@frappe.whitelist()
def move_stock(payload) -> dict:
	"""Move stock from one warehouse to another, anywhere in the chain.

	Not only within the branch: the shops shift stock between themselves
	constantly, and making every one of those wait on a request-and-approve
	round trip was slower than the shop actually works. The Stock Request flow
	is still there for when a branch wants to *ask* rather than take.
	"""
	employee = _me()
	require_permission("Stock Entry", "create")

	data = frappe.parse_json(payload) if isinstance(payload, str) else (payload or {})
	source = data.get("source")
	target = data.get("target")
	known = {row["warehouse"] for row in _network_warehouses()}

	if source not in known or target not in known:
		frappe.throw(_("Pick two warehouses from the list."))
	if source == target:
		frappe.throw(_("Pick two different warehouses."))

	items = [row for row in (data.get("items") or []) if row.get("item_code")
	         and flt(row.get("qty")) > 0]
	if not items:
		frappe.throw(_("Nothing to move."))

	# Stock does not always reach the screen the day it reaches the shelf, and a
	# bill held from that day cannot be completed until the move is on the ledger
	# before it. So the day can be named. It cannot be a day that has not happened.
	posting = getdate(data.get("posting_date") or nowdate())
	if posting > getdate(nowdate()):
		frappe.throw(_("A move cannot be dated in the future."), title=_("Date"))

	for row in items:
		available = _available(row["item_code"], source)
		if flt(row["qty"]) > available + 0.0001:
			frappe.throw(
				_("Only {0} of {1} are available in {2}. {3} were asked for.").format(
					f"{available:g}", row["item_code"], source, f"{flt(row['qty']):g}"),
				title=_("Not enough stock"),
			)

	entry = frappe.new_doc("Stock Entry")
	entry.stock_entry_type = "Material Transfer"
	entry.purpose = "Material Transfer"
	entry.company = frappe.db.get_single_value("Global Defaults", "default_company")
	entry.posting_date = posting
	entry.set_posting_time = 1
	entry.from_warehouse = source
	entry.to_warehouse = target
	if entry.meta.has_field("branch"):
		# The move belongs to the branch the stock leaves, which is whose figure
		# changes; the receiving branch sees it arrive on its own ledger.
		entry.branch = frappe.db.get_value("Warehouse", source, "custom_branch") \
			or employee.branch
	entry.remarks = data.get("remarks")

	for row in items:
		entry.append("items", {
			"item_code": row["item_code"], "qty": flt(row["qty"]),
			"s_warehouse": source, "t_warehouse": target,
			"serial_no": "\n".join(row.get("serials") or []) or None,
			"use_serial_batch_fields": 1 if row.get("serials") else 0,
		})

	entry.flags.ignore_permissions = True
	try:
		entry.insert(ignore_permissions=True)
		entry.submit()
	except frappe.exceptions.ValidationError as error:
		_explain_move(error, posting, source, items)
		raise

	return {"stock_entry": entry.name, "print_url": print_url("Stock Entry", entry.name)}


DAMAGE_TYPE = "Damage Entry"


def _damage_type() -> str:
	"""The Stock Entry Type damaged goods leave under.

	A type of its own rather than a plain Material Issue, so a month's breakages
	can be totalled without anybody reading remarks. ERPNext's `purpose` list is
	fixed and cannot gain a tenth entry, but a type the shop names can sit on
	top of one — which is what a Stock Entry Type is for.
	"""
	if not frappe.db.exists("Stock Entry Type", DAMAGE_TYPE):
		frappe.get_doc({"doctype": "Stock Entry Type", "__newname": DAMAGE_TYPE,
		                "purpose": "Material Issue", "is_standard": 0}
		               ).insert(ignore_permissions=True)
	return DAMAGE_TYPE


@frappe.whitelist()
def damage_entry(payload) -> dict:
	"""Take damaged stock off the shelf for good.

	A Material Issue: the goods leave and nothing comes back for them, which is
	exactly what issuing stock without a destination means. It is written off at
	what it was worth, so the loss lands in the P&L rather than quietly
	shrinking the count.
	"""
	employee = _me()
	require_permission("Stock Entry", "create")

	data = frappe.parse_json(payload) if isinstance(payload, str) else (payload or {})
	source = data.get("source")
	# A branch writes off its own shelf and nobody else's.
	if source not in set(_warehouses(employee.branch)):
		frappe.throw(_("That warehouse does not belong to {0}.").format(employee.branch))

	items = [row for row in (data.get("items") or []) if row.get("item_code")
	         and flt(row.get("qty")) > 0]
	if not items:
		frappe.throw(_("Nothing to write off."))

	reason = (data.get("remarks") or "").strip()
	if not reason:
		frappe.throw(_("Say what happened to it."), title=_("Reason"))

	# Breakages are found on a stocktake and entered days later, so the day can
	# be named. It cannot be a day that has not happened.
	posting = getdate(data.get("posting_date") or nowdate())
	if posting > getdate(nowdate()):
		frappe.throw(_("A damage entry cannot be dated in the future."), title=_("Date"))

	for row in items:
		available = _available(row["item_code"], source)
		if flt(row["qty"]) > available + 0.0001:
			frappe.throw(
				_("Only {0} of {1} are on the shelf in {2}. {3} were written off.").format(
					f"{available:g}", row["item_code"], source, f"{flt(row['qty']):g}"),
				title=_("Not enough stock"),
			)

	entry = frappe.new_doc("Stock Entry")
	entry.stock_entry_type = _damage_type()
	entry.purpose = "Material Issue"
	entry.company = frappe.db.get_single_value("Global Defaults", "default_company")
	entry.posting_date = posting
	entry.set_posting_time = 1
	entry.from_warehouse = source
	if entry.meta.has_field("branch"):
		entry.branch = frappe.db.get_value("Warehouse", source, "custom_branch") \
			or employee.branch
	# The type already says it was damage; the remark says what the damage was.
	entry.remarks = f"{DAMAGE_TYPE}: {reason}"

	for row in items:
		entry.append("items", {
			"item_code": row["item_code"], "qty": flt(row["qty"]),
			"s_warehouse": source,
			"serial_no": "\n".join(row.get("serials") or []) or None,
			"use_serial_batch_fields": 1 if row.get("serials") else 0,
		})

	entry.flags.ignore_permissions = True
	try:
		entry.insert(ignore_permissions=True)
		entry.submit()
	except frappe.exceptions.ValidationError as error:
		_explain_move(error, posting, source, items)
		raise

	entry.reload()
	return {"stock_entry": entry.name, "written_off": flt(entry.total_outgoing_value),
	        "print_url": print_url("Stock Entry", entry.name)}


def _explain_move(error, posting, source: str, items: list[dict]) -> None:
	"""Put the refusals a backdated move meets into words for the shop.

	The stock check above asks what is on the shelf now. Dated to an earlier day
	the question is different — what was on that shelf *then* — and only the
	ledger can answer it, at the point of writing. The answers arrive as
	paragraphs about reconciliations and ledgers, with links into the desk that
	nobody at a counter can open, so they are rewritten here. Too early is by far
	the commonest, and it has a usable answer: the day the stock turned up.
	"""
	name = error.__class__.__name__
	too_early = ("NegativeStock" in name
	             or "SerialNoExistsInFutureTransaction" in name)
	if too_early:
		arrived = _first_seen(items, source)
		frappe.clear_messages()
		frappe.throw(
			_("On {0} this stock was not yet in {1}.").format(
				formatdate(posting), _shelf(source))
			+ (" " + _("It first arrived there on {0} — pick that day or later.")
			   .format(formatdate(arrived)) if arrived
			   else " " + _("Pick a later date.")),
			title=_("Not there on that date"),
		)
	if "StockFreeze" in name:
		frappe.clear_messages()
		frappe.throw(
			_("The books are closed up to a date after {0}, so nothing can be "
			  "moved on that day. Ask a manager.").format(formatdate(posting)),
			title=_("Books closed"),
		)


def _shelf(warehouse: str) -> str:
	"""A warehouse as the screen names it, not as the ledger does."""
	row = frappe.db.get_value("Warehouse", warehouse,
		["custom_branch", "warehouse_name"], as_dict=True)
	if not row:
		return warehouse
	shelf = row.warehouse_name or warehouse
	# Several shelves here are named after their own branch, and "PSLA · PSLA"
	# reads worse than the bare name does.
	if row.custom_branch and row.custom_branch not in shelf:
		return f"{row.custom_branch} · {shelf}"
	return shelf


def _first_seen(items: list[dict], warehouse: str) -> str | None:
	"""The day this stock first reached that shelf, as the ledger has it."""
	codes = [row["item_code"] for row in items]
	if not codes:
		return None
	return frappe.db.get_value(
		"Stock Ledger Entry",
		{"item_code": ("in", codes), "warehouse": warehouse,
		 "actual_qty": (">", 0), "is_cancelled": 0},
		"posting_date", order_by="posting_date asc")


def _count_rate(row: dict, warehouse: str) -> float:
	"""What a counted piece is worth.

	A shelf that already holds some of an item has a valuation, and ERPNext
	keeps it. A shelf that holds none has nothing to keep, and refuses the
	count outright — "Valuation Rate required for Item T100" — which is exactly
	the case a stock take meets: the system says nothing is there and the
	counter is holding four thousand of them.

	So where there is no valuation to inherit, one is worked out: what the
	counter typed, else what the item last cost, else what it sells for. A rate
	of nothing would value the shelf at nothing.
	"""
	typed = flt(row.get("rate"))
	if typed > 0:
		return typed

	item = row["item_code"]
	held = frappe.db.get_value(
		"Bin", {"item_code": item, "warehouse": warehouse},
		["actual_qty", "valuation_rate"], as_dict=True)
	if held and flt(held.actual_qty) and flt(held.valuation_rate) > 0:
		return flt(held.valuation_rate)

	last = flt(frappe.db.get_value("Item", item, "last_purchase_rate"))
	if last > 0:
		return last

	selling = frappe.db.get_value(
		"Item Price", {"item_code": item, "selling": 1}, "price_list_rate",
		order_by="modified desc")
	if flt(selling) > 0:
		return flt(selling)

	frappe.throw(
		_("{0} has never been bought or priced, so a counted piece has no value. "
		  "Put its cost on the line, or record a purchase first.").format(item),
		title=_("No rate for {0}").format(item))


@frappe.whitelist()
def search_countable(query: str = "", warehouse: str | None = None,
                     limit: int = 10) -> list[dict]:
	"""Anything that could be on that shelf, for a stock take.

	`search_stock` offers only what the branch already holds, which is right
	for a transfer and wrong for a count: the whole point of counting is that
	the shelf and the system disagree, and the commonest disagreement is the
	system saying nothing is there. Scanning the barcode of four thousand
	tempered glasses it believes it has none of has to find them.

	So this is the catalogue, matched the same way — name, code, barcode or
	IMEI — carrying what the shelf is currently believed to hold.

	The IMEI half of that sentence was a promise the query did not keep: it
	matched name, code and barcode only, so scanning the number off a handset
	found nothing. A serial is matched against its own name and its `a3_imei_1`,
	and only for serials that exist, so the join stays off the hot path for the
	ordinary case of someone typing a name.
	"""
	_me()
	require_permission("Item", "read")

	query = (query or "").strip()
	if len(query) < 2 or not warehouse:
		return []
	if warehouse not in {row["warehouse"] for row in _network_warehouses()}:
		frappe.throw(_("That warehouse is not one of ours."))

	from a3_retail.utils.compatibility import barcode_clause

	rows = frappe.db.sql(
		f"""
		select i.name as item_code, i.item_name, i.stock_uom,
		       ifnull(i.has_serial_no, 0) as has_serial,
		       ifnull(b.actual_qty, 0) as available
		from `tabItem` i
		left join `tabBin` b on b.item_code = i.name and b.warehouse = %(warehouse)s
		where ifnull(i.disabled, 0) = 0 and ifnull(i.is_stock_item, 0) = 1
		  and (i.name like %(like)s or i.item_name like %(like)s
		       or {barcode_clause("i", "like")}
		       or exists (select 1 from `tabSerial No` sn
		                  where sn.item_code = i.name
		                    and (sn.name = %(exact)s or sn.a3_imei_1 = %(exact)s)))
		order by ifnull(b.actual_qty, 0) desc, i.item_name
		limit %(limit)s
		""",
		{"warehouse": warehouse, "like": f"%{query}%", "exact": query,
		 "limit": cint(limit) or 10},
		as_dict=True,
	)
	return rows


@frappe.whitelist()
def search_used_models(query: str = "", limit: int = 8) -> list[dict]:
	"""Second-hand models only, for taking a handset in over the counter.

	Deliberately narrower than the catalogue search. Buying a phone in against
	an ordinary item would have the resale taxed on the whole price instead of
	the margin, and nothing downstream would notice — so the only models
	offered are the ones that are set up for it.
	"""
	_me()
	require_permission("Item", "read")

	query = (query or "").strip()
	if len(query) < 2:
		return []

	return frappe.db.sql(
		"""
		select i.name as item_code, i.item_name, i.stock_uom,
		       ifnull(i.has_serial_no, 0) as has_serial
		from `tabItem` i
		where ifnull(i.disabled, 0) = 0
		  and ifnull(i.is_stock_item, 0) = 1
		  and ifnull(i.a3_is_margin_scheme, 0) = 1
		  and (i.name like %(like)s or i.item_name like %(like)s)
		order by i.item_name
		limit %(limit)s
		""",
		{"like": f"%{query}%", "limit": cint(limit) or 8}, as_dict=True)


@frappe.whitelist()
def buy_used_device(payload) -> dict:
	"""Take a second-hand handset in over the counter.

	A used phone arrives from a member of the public, not from a distributor:
	there is no bill, no GSTIN and no supplier account. What there is, and what
	the margin scheme needs, is three things — which handset, what was paid for
	it, and who it was bought from. All three are recorded against the piece
	itself, because every used handset is priced on its own and the margin on
	the eventual sale is measured against this one's own cost.

	It books the stock in at what was paid. That is not the shop's usual
	practice — ordinary stock comes in at cost from a bill — but here the two
	are the same number, and it is the number the resale is taxed against.
	"""
	employee = _me()
	require_permission("Stock Entry", "create")

	data = frappe.parse_json(payload) if isinstance(payload, str) else (payload or {})

	item_code = (data.get("item_code") or "").strip()
	if not item_code or not frappe.db.exists("Item", item_code):
		frappe.throw(_("Say which handset this is."))
	if not frappe.db.get_value("Item", item_code, "a3_is_margin_scheme"):
		frappe.throw(
			_("{0} is not set up as a second-hand item, so a resale would be "
			  "taxed on the whole price instead of the margin. Ask head office "
			  "to tick 'Under Margin Scheme' on it first.").format(item_code),
			title=_("Not a second-hand item"))

	serial = (data.get("serial_no") or "").strip()
	if not serial:
		frappe.throw(_("A used handset needs its IMEI. Every one is priced on "
		               "its own, so the number is how its cost is kept."))
	if frappe.db.exists("Serial No", serial):
		frappe.throw(_("{0} is already on file. Check the number on the box.")
		             .format(serial), title=_("Already here"))

	paid = flt(data.get("paid"))
	if paid <= 0:
		frappe.throw(_("Say what was paid for it. The GST on the resale is "
		               "worked out from this figure."))

	seller = (data.get("seller") or "").strip()
	if not seller:
		frappe.throw(_("Record who it was bought from."))

	bought_on = getdate(data.get("date") or nowdate())
	if bought_on > getdate(nowdate()):
		frappe.throw(_("A handset cannot be bought on a day that has not "
		               "happened."), title=_("Date"))

	warehouse = _used_shelf(employee.branch)

	entry = frappe.new_doc("Stock Entry")
	entry.stock_entry_type = "Material Receipt"
	entry.company = frappe.db.get_single_value("Global Defaults", "default_company")
	entry.posting_date = bought_on
	entry.set_posting_time = 1
	if entry.meta.has_field("branch"):
		entry.branch = employee.branch
	entry.remarks = _("Second-hand purchase from {0}").format(seller)
	entry.append("items", {
		"item_code": item_code,
		"qty": 1,
		"t_warehouse": warehouse,
		"basic_rate": paid,
		"use_serial_batch_fields": 1,
		"serial_no": serial,
	})
	entry.flags.ignore_permissions = True
	entry.insert(ignore_permissions=True)
	entry.submit()

	_stamp_provenance(serial, data, seller, paid, bought_on)

	return {
		"entry": entry.name,
		"serial_no": serial,
		"item_code": item_code,
		"warehouse": warehouse,
		"paid": paid,
	}


def _used_shelf(branch: str) -> str:
	"""Where second-hand stock lives at this counter.

	Its own shelf, or the branch's own if none is named — never another
	branch's, and never guessed at.
	"""
	profile = frappe.db.get_value("Branch Profile", {"branch": branch},
	                              ["used_device_warehouse", "default_warehouse"],
	                              as_dict=True)
	warehouse = (profile or {}).get("used_device_warehouse") \
		or (profile or {}).get("default_warehouse")
	if not warehouse:
		frappe.throw(_("{0} has no warehouse to put used stock on. Ask head "
		               "office to set one.").format(branch))
	return warehouse


def _stamp_provenance(serial: str, data: dict, seller: str, paid: float, bought_on):
	"""What the margin scheme needs to be able to show, kept on the handset.

	Written straight to the row rather than through the document: the Serial No
	was created a moment ago by the stock entry, and saving it again would have
	ERPNext re-examine a submitted movement it has no reason to touch.
	"""
	values = {
		"a3_purchase_cost": paid,
		"a3_bought_from": seller[:140],
		"a3_bought_from_mobile": (data.get("mobile") or "").strip()[:20],
		"a3_bought_from_id": (data.get("id_shown") or "").strip()[:140],
		"a3_bought_on": bought_on,
		"a3_device_condition": (data.get("condition") or "").strip(),
	}
	if (data.get("imei") or "").strip():
		values["a3_imei_1"] = data["imei"].strip()

	meta = frappe.get_meta("Serial No")
	for field, value in values.items():
		if meta.has_field(field):
			frappe.db.set_value("Serial No", serial, field, value,
			                    update_modified=False)


@frappe.whitelist()
def scan_for_count(code: str = "", warehouse: str | None = None) -> dict:
	"""Resolve one scan during a stock count.

	A count is taken by reading what is physically on the shelf, one piece at a
	time, so this has to answer for whatever comes off the gun: the IMEI on a
	handset box, the barcode on an accessory, or an item code typed by hand.

	Where it differs from the till's scanner is what it does with a surprise.
	The till refuses a handset that belongs to another branch, because selling
	it would be wrong. A count must not refuse it — a handset found on this
	shelf that the system has filed elsewhere is exactly the kind of thing a
	count exists to discover. So it is reported, with `here` false and the
	shelf it is filed on, and the person counting decides.
	"""
	_me()
	require_permission("Item", "read")

	code = (code or "").strip()
	if not code:
		return {"found": None}
	if not warehouse or warehouse not in {row["warehouse"] for row in _network_warehouses()}:
		frappe.throw(_("That warehouse is not one of ours."))

	serial = frappe.db.get_value(
		"Serial No", {"name": code},
		["name", "item_code", "warehouse", "status", "a3_imei_1"], as_dict=True
	) or frappe.db.get_value(
		"Serial No", {"a3_imei_1": code},
		["name", "item_code", "warehouse", "status", "a3_imei_1"], as_dict=True)

	if serial:
		item = frappe.db.get_value("Item", serial.item_code,
		                           ["item_name", "stock_uom"], as_dict=True) or {}
		return {
			"found": "serial",
			"item_code": serial.item_code,
			"item_name": item.get("item_name") or serial.item_code,
			"stock_uom": item.get("stock_uom"),
			"serial_no": serial.name,
			"imei": serial.a3_imei_1 or serial.name,
			"status": serial.status,
			"where": serial.warehouse,
			"here": serial.warehouse == warehouse,
		}

	item_code = code if frappe.db.exists("Item", code) else frappe.db.get_value(
		"Item Barcode", {"barcode": code}, "parent")
	if item_code:
		item = frappe.db.get_value("Item", item_code,
		                           ["item_name", "stock_uom", "has_serial_no"],
		                           as_dict=True) or {}
		return {
			"found": "item",
			"item_code": item_code,
			"item_name": item.get("item_name") or item_code,
			"stock_uom": item.get("stock_uom"),
			"has_serial": bool(item.get("has_serial_no")),
		}

	return {"found": None, "code": code}


@frappe.whitelist()
def countable_serials(item_code: str, warehouse: str | None = None) -> dict:
	"""Whether this item is counted piece by piece, and which pieces are here.

	The two are separate questions and the screen used to ask only the second,
	inferring the first from the answer: no IMEIs on the shelf was read as "not
	a serialised item". That is wrong in the one case the counter meets most —
	an item whose shelf is empty, or one just switched over to IMEI tracking,
	which by definition has no numbers on file yet. The count then offered a
	plain quantity box and the IMEIs had nowhere to go.

	So the item is asked about itself, and the shelf only about its contents.
	"""
	_me()
	require_permission("Item", "read")

	if not frappe.db.exists("Item", item_code):
		frappe.throw(_("No such item."), title=_("Item"))

	has_serial = bool(frappe.db.get_value("Item", item_code, "has_serial_no"))
	serials = _serials_on_shelf(item_code, warehouse) if (has_serial and warehouse) else []
	return {"item_code": item_code, "has_serial": has_serial, "serials": serials}


def _held_count(name: str, employee):
	"""The held count this counter is allowed to carry on with."""
	name = (name or "").strip()
	if not frappe.db.exists("Stock Count Draft", name):
		frappe.throw(_("That held count no longer exists."))

	doc = frappe.get_doc("Stock Count Draft", name)
	if doc.status == "Posted":
		frappe.throw(_("{0} has already been posted.").format(name),
		             title=_("Already posted"))
	if doc.warehouse not in set(_warehouses(employee.branch)):
		frappe.throw(_("That count belongs to another branch."))
	return doc


def _hold_count(data, items, warehouse, posting, employee, held):
	"""Write the count so far away, without touching stock."""
	import json

	doc = held or frappe.new_doc("Stock Count Draft")
	doc.branch = employee.branch
	doc.warehouse = warehouse
	doc.counted_on = posting
	doc.kind = "Reconciliation" if data.get("kind") == "scan" else "Adjustment"
	doc.reason = (data.get("reason") or "").strip()
	doc.status = "Open"
	doc.lines = json.dumps([
		{"item_code": row["item_code"],
		 "counted": flt(row.get("counted")),
		 "rate": flt(row.get("rate")),
		 "serials": [str(x).strip() for x in (row.get("serials") or []) if str(x).strip()]}
		for row in items
	], indent=1)
	doc.flags.ignore_permissions = True
	doc.save(ignore_permissions=True)
	return {"adjustment": doc.name, "draft": True, "items": len(items),
	        "difference": 0, "retired": []}


@frappe.whitelist()
def load_adjustment(name: str) -> dict:
	"""A held count, in the shape the dialog fills itself from."""
	employee = _me()
	if not _can_adjust():
		frappe.throw(_("Stock is adjusted by head office."), frappe.PermissionError,
		             title=_("Head office only"))
	require_permission("Stock Reconciliation", "read")

	doc = _held_count(name, employee)
	items = []
	for row in doc.rows():
		items.append({
			"item_code": row.get("item_code"),
			"item_name": frappe.db.get_value("Item", row.get("item_code"), "item_name"),
			"counted": flt(row.get("counted")),
			"rate": flt(row.get("rate")),
			"serials": row.get("serials") or [],
		})

	return {
		"name": doc.name,
		"warehouse": doc.warehouse,
		"date": str(doc.counted_on),
		"reason": doc.reason or "",
		"kind": "scan" if doc.kind == "Reconciliation" else "count",
		"items": items,
	}


@frappe.whitelist()
def adjust_stock(payload) -> dict:
	"""Correct the shelf against what is actually on it — a Stock Reconciliation."""
	employee = _me()
	if not _can_adjust():
		frappe.throw(
			_("Stock is adjusted by head office. Tell the admin what the shelf really holds."),
			frappe.PermissionError, title=_("Head office only"),
		)
	require_permission("Stock Reconciliation", "create")

	data = frappe.parse_json(payload) if isinstance(payload, str) else (payload or {})
	warehouse = data.get("warehouse")
	if warehouse not in set(_warehouses(employee.branch)):
		frappe.throw(_("That warehouse does not belong to {0}.").format(employee.branch))

	items = [row for row in (data.get("items") or []) if row.get("item_code")]
	if not items:
		frappe.throw(_("Nothing to adjust."))
	if not (data.get("reason") or "").strip():
		frappe.throw(_("An adjustment needs a reason on it."))

	# A stock take happens on the shop floor and is typed up afterwards. Dated
	# today, a count taken on Sunday sits in the ledger ahead of Monday's sales,
	# and ERPNext then refuses every back-dated movement behind it — which is
	# how "the stock reconciliation exists for future dates, cancel it first"
	# starts turning up on unrelated screens.
	posting = getdate(data.get("date") or nowdate())
	if posting > getdate(nowdate()):
		frappe.throw(_("A shelf cannot be counted on a day that has not happened."),
		             title=_("Date"))

	held = _held_count(data.get("name"), employee) if data.get("name") else None

	# Put aside rather than posted. Held in its own holder because ERPNext
	# drops a reconciliation row whose count already matches the system, and
	# refuses to save at all when every row does — which would quietly lose
	# part of a half-finished count. See `Stock Count Draft`.
	if cint(data.get("draft")):
		return _hold_count(data, items, warehouse, posting, employee, held)

	doc = frappe.new_doc("Stock Reconciliation")
	doc.company = frappe.db.get_single_value("Global Defaults", "default_company")
	doc.posting_date = posting
	doc.set_posting_time = 1
	doc.purpose = "Stock Reconciliation"
	doc.set_warehouse = warehouse
	if doc.meta.has_field("branch"):
		doc.branch = employee.branch
	doc.remarks = data["reason"].strip()

	retiring = []
	for row in items:
		serials = [str(x).strip() for x in (row.get("serials") or []) if str(x).strip()]
		# A piece that is tracked by IMEI has to be counted by its IMEI. Without
		# one ERPNext either refuses in its own words or, where the item carries
		# a number series, invents numbers for handsets nobody read — and a
		# shelf of invented IMEIs is worse than an uncounted one.
		if not serials and flt(row.get("counted")) and frappe.db.get_value(
				"Item", row["item_code"], "has_serial_no"):
			frappe.throw(
				_("{0} is tracked by IMEI, so each piece has to be scanned. "
				  "Scan the number on every box you counted.").format(row["item_code"]),
				title=_("Scan each piece"))
		line = doc.append("items", {
			"item_code": row["item_code"],
			"warehouse": warehouse,
			"qty": flt(row.get("counted")),
			"valuation_rate": _count_rate(row, warehouse),
		})
		if serials:
			# A handset is counted by reading the numbers off the boxes, so the
			# count *is* the list: ERPNext sets the shelf to exactly these
			# pieces, and anything that was there and is not on the list has
			# walked. The quantity follows the list rather than the other way
			# round, so the two can never disagree.
			line.use_serial_batch_fields = 1
			line.serial_no = "\n".join(serials)
			line.qty = len(serials)
			retiring += [s for s in _serials_on_shelf(row["item_code"], warehouse)
			             if s not in set(serials)]

	doc.flags.ignore_permissions = True
	try:
		doc.insert(ignore_permissions=True)
	except frappe.exceptions.ValidationError as error:
		# ERPNext refuses a reconciliation that changes nothing, and says so in
		# its own words. A counter deserves the plain version.
		if "EmptyStockReconciliationItems" in error.__class__.__name__:
			frappe.throw(
				_("The count matches what the system already holds — nothing to adjust."),
				title=_("No difference"),
			)
		raise
	doc.submit()

	if held:
		held.status = "Posted"
		held.posted_as = doc.name
		held.flags.ignore_permissions = True
		held.save(ignore_permissions=True)

	retired = _retire_serials(retiring, doc.name)

	return {"adjustment": doc.name, "difference": flt(doc.difference_amount),
	        "retired": retired,
	        "print_url": print_url("Stock Reconciliation", doc.name)}


@frappe.whitelist()
def shelf_serials(item_code: str, warehouse: str) -> dict:
	"""The IMEIs on a shelf, for the counter to tick off against the boxes.

	Head office only, the same gate as the adjustment itself: this is the one
	screen where a number can be written onto the shelf or taken off it
	without a bill behind it.
	"""
	employee = _me()
	if not _can_adjust():
		frappe.throw(_("Stock is adjusted by head office."),
		             frappe.PermissionError, title=_("Head office only"))
	if warehouse not in set(_warehouses(employee.branch)):
		frappe.throw(_("That warehouse does not belong to {0}.").format(employee.branch))

	return {
		"item_code": item_code,
		"has_serial": bool(frappe.db.get_value("Item", item_code, "has_serial_no")),
		"serials": _serials_on_shelf(item_code, warehouse),
	}


def _serials_on_shelf(item_code: str, warehouse: str) -> list[str]:
	"""The IMEIs this shelf is holding for an item, newest first."""
	return frappe.get_all(
		"Serial No",
		filters={"item_code": item_code, "warehouse": warehouse},
		pluck="name", order_by="creation desc")


def _retire_serials(serials: list[str], adjustment: str) -> list[str]:
	"""A piece that was counted off the shelf is retired, never deleted.

	Deleting would be tidier to look at and would take the handset's history
	with it — which bill it went out on, which job card it came back through,
	what it cost. Inactive keeps all of that and takes it out of stock, which
	is what "it is not on the shelf" actually means.
	"""
	done = []
	for serial in dict.fromkeys(serials):
		if not frappe.db.exists("Serial No", serial):
			continue
		frappe.db.set_value("Serial No", serial, {
			"status": "Inactive", "warehouse": None,
		}, update_modified=False)
		frappe.get_doc("Serial No", serial).add_comment(
			"Comment", text=_("Counted off the shelf by {0}.").format(adjustment))
		done.append(serial)
	return done


def _resolve_master(doctype: str, value: str, refusal: str, **fields) -> str:
	"""Match a brand or a category however it was typed, or add it.

	Both boxes list what is already there and still take a typed answer, because
	the make or the category of the thing in the rep's hand is routinely one the
	catalogue has never carried, and filing a request for master data is not
	something a counter can do with a carton on the floor.

	However it was typed, an existing one is that one — the same reasoning as
	`create_device_model`: without the case-insensitive match the catalogue
	fills up with Vivo, VIVO and vivo, and the reports underneath them stop
	adding up. Minting a genuinely new one needs Create on that doctype, and
	whoever does not hold it is told to pick from the list in those words
	rather than by a permission error naming a doctype.
	"""
	known = frappe.db.sql(
		f"select name from `tab{doctype}` where lower(name) = lower(%s) limit 1", value)
	if known:
		return known[0][0]
	if not frappe.has_permission(doctype, ptype="create"):
		frappe.throw(refusal, title=_("Not on the list"))
	doc = frappe.new_doc(doctype)
	doc.update(fields)
	doc.insert()
	return doc.name


def _item_group_root() -> str:
	"""The tree's own root, which a new category hangs under."""
	return frappe.db.get_value(
		"Item Group", {"is_group": 1, "parent_item_group": ("in", ("", None))}, "name"
	) or "All Item Groups"


@frappe.whitelist()
def create_item(payload) -> dict:
	"""Add a new item to the catalogue, optionally with what is already on the shelf.

	The item master is shared by every branch, so this is deliberately not open to
	every counter — `require_permission` defers to the matrix in
	`setup/permissions.py`, where only A3 Retail Admin holds Create on Item. A
	branch that could mint its own items would end up with the same charger under
	four names and its stock split across all of them.
	"""
	employee = _me()
	require_permission("Item", "create")

	data = frappe.parse_json(payload) if isinstance(payload, str) else (payload or {})

	item_name = (data.get("item_name") or "").strip()
	if not item_name:
		frappe.throw(_("Give the item a name."))

	item_group = (data.get("item_group") or "").strip()
	if not item_group:
		frappe.throw(_("Pick the category this item belongs in."))
	item_group = _resolve_master(
		"Item Group", item_group,
		_("{0} is not one of our categories, and adding a new one is not yours to do. "
		  "Pick the closest one from the list, or ask head office to add it.").format(item_group),
		item_group_name=item_group,
		parent_item_group=_item_group_root(),
		is_group=0,
	)

	# india_compliance refuses to save a sales item without an HSN code, and its
	# own message names a settings page a counter cannot open. Say it plainly and
	# early instead of letting the save fail.
	hsn = (data.get("hsn_code") or "").strip()
	if not hsn and frappe.db.get_single_value("GST Settings", "validate_hsn_code"):
		frappe.throw(
			_("This item needs an HSN code before it can be sold. Ask accounts for the "
			  "code that applies to it."),
			title=_("HSN code missing"),
		)
	if hsn and not frappe.db.exists("GST HSN Code", hsn):
		frappe.throw(_("{0} is not a known HSN code.").format(hsn), title=_("Check the HSN"))

	item_code = (data.get("item_code") or "").strip() or item_name.upper()[:120]
	if frappe.db.exists("Item", item_code):
		frappe.throw(
			_("{0} already exists. Search for it rather than adding it twice.").format(item_code),
			title=_("Already in the catalogue"),
		)

	brand = (data.get("brand") or "").strip()
	if brand:
		brand = _resolve_master(
			"Brand", brand,
			_("{0} is not a make we carry, and adding a new one is not yours to do. "
			  "Pick the make from the list, or ask head office to add it.").format(brand),
			brand=brand,
		)

	# The item, its price and its opening stock are one action to the person at
	# the counter, so they succeed or fail together. Without this, a rejected
	# opening entry would leave the item behind with no stock and no price, and
	# the next attempt would be refused as a duplicate.
	frappe.db.savepoint("a3_new_item")
	try:
		return _create_item(data, employee, item_code, item_name, item_group, hsn, brand)
	except Exception:
		frappe.db.rollback(save_point="a3_new_item")
		raise


def _create_item(data, employee, item_code, item_name, item_group, hsn, brand) -> dict:
	doc = frappe.new_doc("Item")
	doc.item_code = item_code
	doc.item_name = item_name[:140]
	doc.item_group = item_group
	doc.stock_uom = (data.get("uom") or "Nos").strip() or "Nos"
	# A fitting charge or a screen-guard application is bought and sold but
	# never counted, and ERPNext will not let a non-stock item near a warehouse
	# — which is exactly the behaviour wanted.
	doc.is_stock_item = 0 if cint(data.get("is_service")) else 1
	doc.is_sales_item = 1
	doc.is_purchase_item = 1
	doc.include_item_in_manufacturing = 0
	if brand:
		doc.brand = brand
	if hsn:
		doc.gst_hsn_code = hsn
	if cint(data.get("has_serial")) and doc.is_stock_item:
		doc.has_serial_no = 1
	description = (data.get("description") or "").strip()
	if description:
		doc.description = description[:500]
	# The rate is picked on the form as a number; it is stored as the template
	# that carries it, which is what the invoice reads when it works out GST.
	template = (data.get("tax_template") or "").strip()
	if template:
		if not frappe.db.exists("Item Tax Template", template):
			frappe.throw(_("{0} is not a tax rate on this site.").format(template))
		doc.append("taxes", {"item_tax_template": template})
	if flt(data.get("reorder_level")):
		doc.safety_stock = flt(data["reorder_level"])
	barcode = (data.get("barcode") or "").strip()
	if barcode and not frappe.db.exists("Item Barcode", {"barcode": barcode}):
		doc.append("barcodes", {"barcode": barcode})
	doc.insert()

	selling = flt(data.get("selling_rate"))
	if selling > 0:
		price = frappe.new_doc("Item Price")
		price.item_code = doc.name
		price.price_list = _selling_price_list(employee.branch)
		price.price_list_rate = selling
		price.insert(ignore_permissions=True)

	# Both figures belong on the item, the way the shop is used to seeing them:
	# what it costs and what it sells for. The cost was only ever used to value
	# the opening stock, so an item catalogued without an opening forgot it
	# entirely and the next purchase had nothing to suggest.
	set_buying_rate(doc.name, flt(data.get("purchase_rate")))

	# Opening stock is optional: the counter may be cataloguing something it has
	# not received yet.
	opening = flt(data.get("opening_qty")) if doc.is_stock_item else 0
	reconciliation = None
	if opening > 0:
		warehouse = data.get("warehouse")
		if warehouse not in set(_warehouses(employee.branch)):
			frappe.throw(_("That warehouse does not belong to {0}.").format(employee.branch))

		rate = flt(data.get("purchase_rate")) or selling
		if rate <= 0:
			frappe.throw(
				_("Opening stock needs a cost per piece, so the stock has a value."),
				title=_("Cost missing"),
			)

		company = frappe.db.get_single_value("Global Defaults", "default_company")
		abbr = frappe.get_cached_value("Company", company, "abbr")

		# An opening entry books the other side against an asset/liability account,
		# not an expense — ERPNext refuses the document otherwise.
		difference = f"Temporary Opening - {abbr}"
		if not frappe.db.exists("Account", difference):
			difference = f"Stock Adjustment - {abbr}"

		reco = frappe.new_doc("Stock Reconciliation")
		reco.company = company
		reco.posting_date = getdate(nowdate())
		reco.set_posting_time = 1
		reco.purpose = "Opening Stock"
		reco.expense_account = difference
		reco.set_warehouse = warehouse
		if reco.meta.has_field("branch"):
			reco.branch = employee.branch
		reco.remarks = _("Opening stock for a newly added item")
		reco.append("items", {"item_code": doc.name, "warehouse": warehouse,
		                      "qty": opening, "valuation_rate": rate})
		reco.flags.ignore_permissions = True
		reco.insert(ignore_permissions=True)
		reco.submit()
		reconciliation = reco.name

	return {
		"item_code": doc.name,
		"item_name": doc.item_name,
		"item_group": doc.item_group,
		"opening_qty": opening,
		"reconciliation": reconciliation,
	}


def set_buying_rate(item_code: str, rate: float) -> None:
	"""What the shop last paid for this item, kept on the item itself.

	One buying price per item, replaced rather than stacked: a shop wants to know
	today's cost, and a pile of historic rows is how ERPNext ends up quoting a
	two-year-old figure on a purchase.
	"""
	rate = flt(rate)
	if rate <= 0:
		return
	existing = frappe.db.get_value(
		"Item Price", {"item_code": item_code, "price_list": "Standard Buying",
		               "buying": 1}, "name")
	if existing:
		frappe.db.set_value("Item Price", existing, "price_list_rate", rate)
	else:
		price = frappe.new_doc("Item Price")
		price.item_code = item_code
		price.price_list = "Standard Buying"
		price.buying = 1
		price.price_list_rate = rate
		price.flags.ignore_permissions = True
		price.insert(ignore_permissions=True)
	if frappe.db.has_column("Item", "last_purchase_rate"):
		frappe.db.set_value("Item", item_code, "last_purchase_rate", rate,
		                    update_modified=False)


def set_selling_rate(item_code: str, rate: float, branch: str) -> None:
	"""The price the shop asks for this item, replaced rather than stacked."""
	rate = flt(rate)
	if rate <= 0:
		return
	price_list = _selling_price_list(branch)
	existing = frappe.db.get_value(
		"Item Price", {"item_code": item_code, "price_list": price_list, "selling": 1}, "name")
	if existing:
		frappe.db.set_value("Item Price", existing, "price_list_rate", rate)
		return
	price = frappe.new_doc("Item Price")
	price.item_code = item_code
	price.price_list = price_list
	price.selling = 1
	price.price_list_rate = rate
	price.flags.ignore_permissions = True
	price.insert(ignore_permissions=True)


def _selling_price_list(branch: str) -> str:
	"""The price list this branch sells from."""
	return frappe.db.get_value("Branch Profile", {"branch": branch}, "default_price_list") \
		or "Standard Selling"


@frappe.whitelist()
def request_procurement(payload) -> dict:
	"""Nothing in the network — ask head office to buy it. A Material Request."""
	employee = _me()
	require_permission("Material Request", "create")

	data = frappe.parse_json(payload) if isinstance(payload, str) else (payload or {})
	items = [row for row in (data.get("items") or []) if row.get("item_code")
	         and flt(row.get("qty")) > 0]
	if not items:
		frappe.throw(_("Add at least one item."))

	profile = _profile(employee.branch)
	warehouse = data.get("warehouse") or profile.default_warehouse
	required_by = data.get("required_by") or frappe.utils.add_days(nowdate(), 7)

	doc = frappe.new_doc("Material Request")
	doc.material_request_type = "Purchase"
	doc.company = frappe.db.get_single_value("Global Defaults", "default_company")
	doc.transaction_date = getdate(nowdate())
	doc.schedule_date = getdate(required_by)
	if doc.meta.has_field("branch"):
		doc.branch = employee.branch
	doc.set_warehouse = warehouse

	for row in items:
		doc.append("items", {
			"item_code": row["item_code"],
			"qty": flt(row["qty"]),
			"warehouse": warehouse,
			"schedule_date": getdate(required_by),
		})

	doc.flags.ignore_permissions = True
	doc.insert(ignore_permissions=True)
	doc.submit()

	if data.get("reason"):
		doc.add_comment("Comment", _("Raised from the branch stock desk: {0}").format(
			data["reason"]))

	return {"material_request": doc.name, "status": doc.status,
	        "print_url": print_url("Material Request", doc.name)}


@frappe.whitelist()
def serials(item_code: str, warehouse: str, limit: int = 100) -> list[dict]:
	"""The exact IMEIs available to move, so a transfer names them."""
	_me()
	require_permission("Serial No", "read")

	return frappe.db.sql(
		"""
		select s.name as serial_no, coalesce(nullif(s.a3_imei_1, ''), s.name) as imei,
		       s.item_code, s.warehouse, s.status
		from `tabSerial No` s
		where s.item_code = %(item_code)s and s.warehouse = %(warehouse)s and s.status = 'Active'
		order by s.creation limit %(limit)s
		""",
		{"item_code": item_code, "warehouse": warehouse, "limit": cint(limit) or 100},
		as_dict=True,
	)


@frappe.whitelist()
def print_url(doctype: str, name: str) -> str:
	"""The application's own print route — no second print system on this page."""
	_me()
	from urllib.parse import urlencode

	formats = {
		"Stock Request": "Stock Transfer Note",
		"Stock Entry": "Stock Transfer Note",
		"Purchase Invoice": "A3 Purchase Invoice",
		# Without this a Sales Invoice — a credit note raised off the returns
		# screen is one — fell through to ERPNext's own sheet, which is not
		# the shop's and carries none of its branding.
		"Sales Invoice": "Retail Tax Invoice",
	}
	query = {"doctype": doctype, "name": name, "no_letterhead": 0, "_lang": "en"}
	chosen = formats.get(doctype)
	if chosen and frappe.db.exists("Print Format", chosen):
		query["format"] = chosen

	return f"/api/method/frappe.utils.print_format.download_pdf?{urlencode(query)}"


@frappe.whitelist()
def search_stock(query: str = "", warehouse: str | None = None,
                 limit: int = 10) -> list[dict]:
    """Items on a particular shelf, for the move and adjust screens.

    Scoped to the warehouse the stock is coming out of, because an item the
    branch does not hold is not a candidate for moving: offering the whole
    catalogue here is how somebody picks a line that then fails on submit for
    want of stock.

    Matched on name, code, barcode or IMEI — the counter has the box in hand and
    whichever number is printed on it is the one they will type.
    """
    _me()
    require_permission("Item", "read")

    query = (query or "").strip()
    if len(query) < 2 or not warehouse:
        return []
    if warehouse not in {row["warehouse"] for row in _network_warehouses()}:
        frappe.throw(_("That warehouse is not one of ours."))

    from a3_retail.utils.compatibility import barcode_clause, serial_clause

    rows = frappe.db.sql(
        f"""
        select i.name as item_code, i.item_name, i.stock_uom,
               ifnull(i.has_serial_no, 0) as has_serial,
               b.actual_qty - ifnull(b.reserved_qty, 0) as available
        from `tabBin` b
        join `tabItem` i on i.name = b.item_code
        where b.warehouse = %(warehouse)s
          and b.actual_qty - ifnull(b.reserved_qty, 0) > 0
          and i.disabled = 0
          and (i.name like %(like)s or i.item_name like %(like)s
               or {barcode_clause("i", "like")}
               or {serial_clause("i", "like")})
        order by i.item_name
        limit %(limit)s
        """,
        {"warehouse": warehouse, "like": f"%{query}%",
         "limit": min(max(cint(limit) or 10, 1), 40)},
        as_dict=True,
    )
    for row in rows:
        row["available"] = flt(row["available"])
    return rows
