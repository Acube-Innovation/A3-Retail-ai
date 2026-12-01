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

import frappe
from frappe import _
from frappe.utils import cint

from a3_retail.api import parse_payload, require_branch_access, require_permission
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
