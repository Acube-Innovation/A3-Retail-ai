# Copyright (c) 2026, Acube Innovations Pvt Ltd and contributors
# For license information, please see license.txt
"""Settings the counter can change for itself — /retail/settings.

Two things live here, and they are only together because they are both
"how this branch prints".

**Printers.** One record per physical printer, saying which kind it is and
whether it should print without the dialogue. The list of printers a till
actually has cannot come from the server: a browser is not allowed to see
what is plugged into the computer it is running on, so the screen asks the
till's own print helper and the server only stores the answer. Everything
here is scoped to the branch the person is standing in.

**What goes on the bill.** The flags that decide whether a bill carries the
time, the item description, a signature box and the rest. They sit on Branch
Profile beside the trade name and the terms, because they are all answers to
the same question — what this branch's bill looks like.
"""

import re

import frappe
from frappe import _
from frappe.utils import cint

from a3_retail.api import (
	parse_payload,
	require_branch_access,
	require_permission,
	require_role,
)
from a3_retail.api.staff import _me

KINDS = ("Thermal", "Label", "A4")

# The flags on Branch Profile this screen is allowed to write. Anything not
# named here cannot be reached from the counter, whatever the browser sends.
BILL_FLAGS = (
	"show_item_description",
	"show_bill_time",
	"show_previous_balance",
	"show_shop_number",
	"show_our_signature_box",
	"show_customer_signature_box",
	"thermal_by_default",
)
BILL_TEXT = ("serial_wording",)
BILL_CHOICE = {"thermal_paper": ("2 inch", "3 inch")}


# ------------------------------------------------------------------ reading


@frappe.whitelist()
def overview() -> dict:
	"""Everything the Settings screen needs in one call."""
	me = _me()
	require_permission("Branch Printer", "read")
	return {
		"branch": me.branch,
		"printers": _printers(me.branch),
		"bill": _bill(me.branch),
		"kinds": list(KINDS),
		# The helper only answers pages from the address it was told about, so
		# the screen shows this when the two do not line up.
		"origin": frappe.utils.get_url().rstrip("/"),
	}


def _printers(branch: str) -> list[dict]:
	return frappe.get_all(
		"Branch Printer",
		filters={"branch": branch},
		fields=["name", "printer_label", "printer_type", "queue", "till",
		        "is_default", "direct_print", "copies", "paper_size",
		        "print_format", "send_raw", "is_active", "notes"],
		order_by="printer_type asc, printer_label asc")


def _bill(branch: str) -> dict:
	profile = frappe.db.get_value(
		"Branch Profile", {"branch": branch},
		list(BILL_FLAGS) + list(BILL_TEXT) + list(BILL_CHOICE), as_dict=True)
	if not profile:
		return {}
	out = {flag: cint(profile.get(flag)) for flag in BILL_FLAGS}
	out.update({field: profile.get(field) or "" for field in BILL_TEXT})
	out.update({field: profile.get(field) or "" for field in BILL_CHOICE})
	return out


@frappe.whitelist()
def my_printers() -> dict:
	"""The printers this branch prints through, for the screens that print.

	Deliberately thin: every screen asks for this before printing, so it
	carries only what the browser needs to pick a queue and nothing that
	would make it worth caching anywhere. `till` comes back with each one
	because the browser, not the server, is the only thing that knows which
	computer it is running on.
	"""
	me = _me()
	require_permission("Branch Printer", "read")
	return {"printers": frappe.get_all(
		"Branch Printer",
		filters={"branch": me.branch, "is_active": 1, "direct_print": 1},
		fields=["printer_type", "queue", "till", "is_default", "copies",
		        "send_raw", "print_format"],
		order_by="is_default desc, printer_label asc")}


# ------------------------------------------------------------------ writing


@frappe.whitelist()
def save_printer(data) -> dict:
	"""Add a printer or change one. The branch is never taken from the browser."""
	me = _me()
	data = parse_payload(data)
	name = (data.get("name") or "").strip()

	if name:
		doc = frappe.get_doc("Branch Printer", name)
		_must_be_mine(doc, me.branch)
		require_permission("Branch Printer", "write", doc)
	else:
		require_permission("Branch Printer", "create")
		doc = frappe.new_doc("Branch Printer")
		doc.branch = me.branch

	doc.printer_label = (data.get("printer_label") or "").strip()
	doc.queue = (data.get("queue") or "").strip()
	doc.printer_type = data.get("printer_type")
	if doc.printer_type not in KINDS:
		frappe.throw(_("Say whether this is a thermal, label or A4 printer."),
		             title=_("Which kind?"))
	if not doc.printer_label:
		frappe.throw(_("Give the printer a name the counter will recognise."),
		             title=_("Name it"))
	if not doc.queue:
		frappe.throw(_("Pick the printer from the list the till reported."),
		             title=_("Which printer?"))

	doc.is_default = cint(data.get("is_default"))
	doc.direct_print = cint(data.get("direct_print"))
	doc.send_raw = cint(data.get("send_raw"))
	doc.is_active = cint(data.get("is_active", 1))
	doc.copies = cint(data.get("copies") or 1)
	doc.paper_size = (data.get("paper_size") or "").strip()
	# A queue name only means something on the machine it is plugged into, so
	# a shop with two tills needs to say which one. Empty means any of them.
	doc.till = (data.get("till") or "").strip()[:120]
	doc.print_format = data.get("print_format") or None
	doc.notes = (data.get("notes") or "").strip()

	doc.save()
	return {"name": doc.name, "printers": _printers(me.branch)}


@frappe.whitelist()
def remove_printer(name: str) -> dict:
	me = _me()
	doc = frappe.get_doc("Branch Printer", name)
	_must_be_mine(doc, me.branch)
	require_permission("Branch Printer", "delete", doc)
	doc.delete()
	return {"printers": _printers(me.branch)}


@frappe.whitelist()
def save_bill(data) -> dict:
	"""Write the bill flags, taking only the fields this screen owns.

	Branch Profile also carries the branch's warehouses, cost centres and
	accounts, which a counter must not be able to touch — so this does not ask
	for write on the doctype and does not get it. It saves past permissions
	having first narrowed itself to one branch, the person's own, and to the
	nine presentation fields named at the top of this module. A field the
	browser sends that is not on that list is ignored, not refused, because
	the browser is not the thing being trusted here."""
	me = _me()
	data = parse_payload(data)
	profile = frappe.db.get_value("Branch Profile", {"branch": me.branch}, "name")
	if not profile:
		frappe.throw(_("This branch has no profile to save against."),
		             title=_("Nothing to save to"))
	require_branch_access(me.branch)
	doc = frappe.get_doc("Branch Profile", profile)

	for flag in BILL_FLAGS:
		if flag in data:
			doc.set(flag, cint(data.get(flag)))
	for field in BILL_TEXT:
		if field in data:
			doc.set(field, (data.get(field) or "").strip()[:140])
	for field, allowed in BILL_CHOICE.items():
		if field in data:
			value = data.get(field)
			if value and value not in allowed:
				frappe.throw(_("{0} is not one of the sizes this printer takes.").format(value))
			doc.set(field, value)

	doc.save(ignore_permissions=True)
	return {"bill": _bill(me.branch)}


def _must_be_mine(doc, branch: str):
	"""A counter may only touch its own branch's printers."""
	require_branch_access(doc.branch)
	if doc.branch != branch:
		frappe.throw(_("That printer belongs to another branch."),
		             frappe.PermissionError)


# ---------------------------------------------------------------- the admin
#
# Everything above is scoped to the branch the person is standing in — that is
# the whole point of it. What follows is the other half: the owner looking at
# all seven counters at once, from the same screen, instead of being sent into
# the desk to change a shop's opening time.
#
# One gate, `_admin()`, and every endpoint below opens with it. The screen also
# hides the panel, but a hidden panel is a decoration: the gate is here.

ADMIN_ROLES = {"A3 Retail Admin", "System Manager"}

# What the admin may write on a branch, and nothing else. A list rather than
# "whatever was sent" because this screen can reach every branch, and a field
# nobody meant to expose is reachable from all seven at once.
BRANCH_FIELDS = (
	"is_active", "branch_manager", "service_manager",
	"working_hours_from", "working_hours_to", "weekly_off",
	"trade_name", "service_tagline", "invoice_terms",
	"bank_holder_name", "bank_account_no", "bank_ifsc", "bank_name",
	"google_review_code", "whatsapp_sender_sales", "whatsapp_sender_service",
	"default_tat_hours", "contact_no", "branch_email",
)

# The shop-wide rules, which live on the A3 Retail Settings single.
SERVICE_RULES = (
	"require_device_photos", "min_photos", "require_signature",
	"require_delivery_otp", "activate_communication_rules",
)

PREFIX_SHAPE = "^[A-Z]{2,4}$"


def _admin():
	"""The owner, or somebody the owner has made one. Refuses everyone else.

	`require_role` already lets System Manager and A3 Retail Admin through
	whatever it is handed, so naming the admin role says what is meant and
	adds nothing that was not already allowed.

	Every writing endpoint below calls `require_role` itself as well as this.
	That is not belt and braces for its own sake: `setup/audit.py` reads the
	source of anything that saves past permissions and wants to find the
	guard in the function it is reading, not one call further down. A guard
	it cannot see is a guard the next person cannot see either.
	"""
	require_role("A3 Retail Admin")
	return _me()


@frappe.whitelist()
def may_administer() -> bool:
	"""Whether to draw the panel at all. Not a permission — the endpoints
	each have their own gate — just so the screen can stay quiet."""
	_me()
	return bool(ADMIN_ROLES & set(frappe.get_roles()))


@frappe.whitelist()
def admin_overview() -> dict:
	"""Every branch, and the shop-wide rules, in one call."""
	require_role("A3 Retail Admin")
	_admin()

	branches = frappe.get_all(
		"Branch Profile",
		fields=["name", "branch", "branch_code", "site", "branch_type", "is_active",
		        "invoice_prefix"] + [f for f in BRANCH_FIELDS if f != "is_active"],
		order_by="site, branch")

	for row in branches:
		row["next_number"] = _next_number(row.get("invoice_prefix"))
		row["working_hours_from"] = _clock(row.get("working_hours_from"))
		row["working_hours_to"] = _clock(row.get("working_hours_to"))

	rules = frappe.db.get_value("A3 Retail Settings", "A3 Retail Settings",
	                            list(SERVICE_RULES), as_dict=True) or {}

	return {
		"branches": branches,
		"rules": {key: cint(rules.get(key)) if key != "min_photos"
		          else (cint(rules.get(key)) or 1) for key in SERVICE_RULES},
		"managers": frappe.get_all("Employee", filters={"status": "Active"},
		                           fields=["name", "employee_name", "branch"],
		                           order_by="employee_name"),
		"senders": frappe.get_all("WhatsApp Sender Profile",
		                          fields=["name", "profile_name", "stream"],
		                          order_by="profile_name"),
		"weekdays": ["", "Sunday", "Monday", "Tuesday", "Wednesday", "Thursday",
		             "Friday", "Saturday"],
	}


def _clock(value) -> str:
	"""A Time comes back as a timedelta, and `17:58:46.322398` is what a bad
	default looks like. Either way the screen wants `HH:MM`."""
	if not value:
		return ""
	text = str(value)
	return text[:5] if len(text) >= 5 else text


def _next_number(prefix: str | None) -> str:
	"""What the next sale at a counter on this prefix will be called."""
	if not prefix:
		return ""
	from a3_retail.utils.mbb_series import FY

	series = f"{prefix}/SL/{FY}/"
	current = frappe.db.sql("select current from tabSeries where name = %s", series)
	return f"{series}{int(current[0][0] or 0) + 1 if current else 1}"


# ------------------------------------------------------------------ writing


@frappe.whitelist()
def save_numbering(branch: str, prefix: str, counter=None) -> dict:
	"""Set a counter's bill prefix, and optionally where its numbering is up to.

	The counter only ever goes **up**. Lowering it would hand the next bill a
	number some existing bill already carries, and two bills with one number
	under one GSTIN is the thing this whole series arrangement exists to stop.
	"""
	require_role("A3 Retail Admin")
	_admin()
	prefix = (prefix or "").strip().upper()
	if not re.match(PREFIX_SHAPE, prefix):
		frappe.throw(_("A prefix is two to four letters, like PT or SV."),
		             title=_("That is not a prefix"))

	name = frappe.db.get_value("Branch Profile", {"branch": branch}, "name")
	if not name:
		frappe.throw(_("There is no branch called {0}.").format(branch))
	frappe.db.set_value("Branch Profile", name, "invoice_prefix", prefix,
	                    update_modified=False)

	raised = None
	if counter not in (None, ""):
		raised = _raise_counter(prefix, cint(counter))

	frappe.clear_cache(doctype="Branch Profile")
	frappe.db.commit()
	return {"branch": branch, "prefix": prefix, "next_number": _next_number(prefix),
	        "counter_raised": raised}


def _raise_counter(prefix: str, wanted: int) -> bool:
	from a3_retail.utils.mbb_series import FY

	series = f"{prefix}/SL/{FY}/"
	current = frappe.db.sql("select current from tabSeries where name = %s", series)
	if not current:
		frappe.db.sql("insert into tabSeries (name, current) values (%s, %s)",
		              (series, wanted))
		return True
	if int(current[0][0] or 0) >= wanted:
		frappe.throw(
			_("{0} is already at {1}. A counter can only be moved forward — "
			  "setting it back would give the next bill a number another bill "
			  "already has.").format(series, current[0][0]),
			title=_("That would reuse a bill number"))
	frappe.db.sql("update tabSeries set current = %s where name = %s", (wanted, series))
	return True


@frappe.whitelist()
def save_branch(branch: str, data) -> dict:
	"""Change one branch, from the allowlist and nothing else."""
	require_role("A3 Retail Admin")
	_admin()
	fields = parse_payload(data)
	name = frappe.db.get_value("Branch Profile", {"branch": branch}, "name")
	if not name:
		frappe.throw(_("There is no branch called {0}.").format(branch))

	doc = frappe.get_doc("Branch Profile", name)
	touched = []
	for field in BRANCH_FIELDS:
		if field not in fields:
			continue
		value = fields[field]
		if field in ("is_active",):
			value = cint(value)
		doc.set(field, value)
		touched.append(field)

	doc.flags.ignore_permissions = True
	doc.save(ignore_permissions=True)
	frappe.db.commit()
	return {"branch": branch, "saved": touched}


@frappe.whitelist()
def save_service_rules(data) -> dict:
	"""The rules that apply to every bench, not to one."""
	require_role("A3 Retail Admin")
	_admin()
	fields = parse_payload(data)
	settings = frappe.get_single("A3 Retail Settings")
	touched = []
	for rule in SERVICE_RULES:
		if rule not in fields:
			continue
		value = cint(fields[rule])
		if rule == "min_photos":
			value = max(1, min(value, 4))
		settings.set(rule, value)
		touched.append(rule)

	settings.flags.ignore_permissions = True
	settings.save(ignore_permissions=True)
	frappe.db.commit()
	return {"saved": touched}


@frappe.whitelist()
def till_access() -> dict:
	"""Which tills each login may work, for the admin panel."""
	require_role("A3 Retail Admin")
	_admin()

	tills = frappe.get_all(
		"Employee",
		filters={"status": "Active", "user_id": ["is", "set"], "branch": ["is", "set"]},
		fields=["name", "employee_name", "user_id", "branch",
		        "a3_can_switch_counter", "a3_extra_counters"],
		order_by="branch, employee_name")

	for row in tills:
		row["extra"] = [line.strip() for line
		                in (row.get("a3_extra_counters") or "").splitlines() if line.strip()]
		row["same_site"] = cint(row.get("a3_can_switch_counter"))

	return {
		"tills": tills,
		"branches": frappe.get_all("Branch Profile", filters={"is_active": 1},
		                           fields=["branch", "branch_code", "site"],
		                           order_by="site, branch"),
	}


@frappe.whitelist()
def save_till_access(employee: str, branches=None, same_site=None) -> dict:
	"""Grant a login the other tills it may work.

	No password is involved, which is the point: the counter picks the till
	from the dropdown at the top of the screen and carries on. So the list is
	a permission, and it is written from here and nowhere else — a till
	cannot widen its own.
	"""
	require_role("A3 Retail Admin")
	_admin()

	if not frappe.db.exists("Employee", employee):
		frappe.throw(_("There is no such login."))

	wanted = parse_payload(branches) if isinstance(branches, str) else (branches or [])
	if isinstance(wanted, dict):
		wanted = wanted.get("branches") or []

	home = frappe.db.get_value("Employee", employee, "branch")
	real = frappe.get_all("Branch Profile",
	                      filters={"branch": ["in", list(wanted)], "is_active": 1},
	                      pluck="branch")
	# Its own branch is not an "other till", and a name that is not a branch
	# is dropped rather than stored — a dead option in the dropdown is worse
	# than none.
	keep = sorted({branch for branch in real if branch != home})

	frappe.db.set_value("Employee", employee, "a3_extra_counters", "\n".join(keep),
	                    update_modified=False)
	if same_site is not None:
		frappe.db.set_value("Employee", employee, "a3_can_switch_counter",
		                    cint(same_site), update_modified=False)

	# The till's own session caches its roles and its home page, and
	# `_active_branch` reads a branch it chose earlier — that one is checked
	# against the permitted list every time, so a grant withdrawn here stops
	# working without anything else being cleared.
	frappe.clear_cache(user=frappe.db.get_value("Employee", employee, "user_id"))
	frappe.db.commit()
	return {"employee": employee, "granted": keep,
	        "dropped": sorted(set(wanted) - set(keep))}
