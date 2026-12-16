# Copyright (c) 2026, Acube Innovations Pvt Ltd and contributors
# For license information, please see license.txt
"""Role permission matrix (scope 13.2) applied as Custom DocPerm.

Data-driven on purpose: later build steps only append rows to `PERMISSION_MATRIX`
and re-run `run()`. `frappe.permissions.add_permission` copies the standard
DocPerms into Custom DocPerm the first time it touches a doctype, so adding a
role to a core doctype never silently drops ERPNext's own permissions.

Legend: C=create R=read U=write D=delete S=submit/cancel/amend
"""

import frappe
from frappe.permissions import add_permission, update_permission_property

PTYPE_MAP = {
	"C": ("create",),
	"R": ("read",),
	"U": ("write",),
	"D": ("delete",),
	"S": ("submit", "cancel", "amend"),
	# "L" is select-only: the role may reference the record from a link field but
	# cannot open or list it. ERPNext checks for exactly this on Account.
	"L": ("select",),
}

# doctype -> {role: flags}
PERMISSION_MATRIX: dict[str, dict[str, str]] = {
	# ---------------------------------------------------------------- service
	"Service Job Card": {
		"A3 Retail Admin": "CRUDS",
		"Branch Manager": "CRUDS",
		"Service Manager": "CRUDS",
		"Sales Executive": "R",
		"Reception Executive": "CRUS",
		# Submit, because that is what Frappe calls changing a submitted
		# document. Sixty-six fields on this doctype are marked allow_on_submit
		# — status, diagnosis, the assigned technician, the accessory
		# checklist — so the whole repair is meant to happen after the card is
		# submitted, and without this a technician cannot move their own job
		# card a single step. They still cannot create one: reception books,
		# the bench works.
		"Technician": "RUS",
		"Store Keeper": "R",
		"Accounts Manager": "R",
		"Telecaller": "R",
	},
	"Service Estimate": {
		"A3 Retail Admin": "CRUDS",
		"Branch Manager": "CRUDS",
		"Service Manager": "CRUDS",
		"Sales Executive": "R",
		"Reception Executive": "R",
		"Technician": "CRU",
		"Accounts Manager": "R",
	},
	"Service Issue Type": {
		"A3 Retail Admin": "CRUD",
		"Service Manager": "CRUD",
		"Branch Manager": "R",
		"Technician": "R",
		"Reception Executive": "R",
	},
	"Service TAT Policy": {
		"A3 Retail Admin": "CRUD",
		"Service Manager": "CRUD",
		"Branch Manager": "R",
		"Technician": "R",
	},
	"Technician Profile": {
		"A3 Retail Admin": "CRUD",
		"Service Manager": "CRUD",
		"Branch Manager": "R",
		"Technician": "R",
	},
	# Three masters the branch app leans on everywhere. Reports filter their rows
	# against read permission on whatever a Link column points at, so a person
	# who cannot read Employee cannot see a technician-productivity report at
	# all. Read only — none of these are edited from the shop floor.
	"Employee": {
		"A3 Retail Admin": "R",
		"Branch Manager": "R",
		"Service Manager": "R",
		"Accounts Manager": "R",
		"Store Keeper": "R",
	},
	# The branch stock desk raises requests and adjusts its own shelves; buying
	# stays with head office. Read on the purchase documents so a branch can see
	# what is on order for it, without being able to order anything.
	"Material Request": {
		"A3 Retail Admin": "CRUDS",
		"Branch Manager": "CRUS",
		"Store Keeper": "CRUS",
		"Service Manager": "R",
		"Accounts Manager": "R",
	},
	# Correcting a count is the one action that makes stock appear from nothing:
	# a reconciliation sets a figure rather than moving it, so a wrong number
	# typed here is a loss nobody can trace to a document. Head office does it;
	# a branch that finds the shelf wrong says so and it is corrected centrally.
	"Stock Reconciliation": {
		"A3 Retail Admin": "CRUDS",
		"Branch Manager": "R",
		"Store Keeper": "R",
		"Service Manager": "R",
		"Accounts Manager": "R",
		"Auditor": "R",
	},
	"Purchase Order": {
		"A3 Retail Admin": "CRUDS",
		"Branch Manager": "R",
		"Store Keeper": "R",
		"Accounts Manager": "CRUDS",
		"Auditor": "R",
	},
	"Purchase Receipt": {
		"A3 Retail Admin": "CRUDS",
		"Branch Manager": "CRUS",
		"Store Keeper": "CRUS",
		# A counter signs for what it is sent, long before the distributor's
		# bill turns up. Without this the box sits on the floor unaccounted
		# for. `Sales Executive` is the one role every branch holds, so it is
		# what makes Goods In reach all seven rather than the service two.
		"Service Manager": "CRUS",
		"Reception Executive": "CRUS",
		"Sales Executive": "CRUS",
		"Accounts Manager": "R",
		"Auditor": "R",
	},
	# A category or a make typed into the New Item box that the catalogue has
	# never carried. Whoever may add an item may add these: a counter holding
	# Create on Item but not on Item Group could fill in the whole New Item
	# form and then be refused at the save, with the carton still on the floor
	# and nothing it could do about it. `_resolve_master` matches an existing
	# one however it was typed, so this does not fill the tree with Printer,
	# PRINTER and printer.
	"Item Group": {
		"A3 Retail Admin": "CRU",
		"Branch Manager": "CR",
		"Service Manager": "CR",
		"Sales Executive": "CR",
		"Store Keeper": "CR",
	},
	"Brand": {
		"A3 Retail Admin": "CRUD",
		"Branch Manager": "CR",
		# The same reasoning as Device Model below: a shop services makes it has
		# never sold, and a counter that can name the model but not the make
		# cannot book the handset in front of it. `create_device_model` matches
		# an existing make however it was typed, so this does not open the door
		# to Vivo, VIVO and vivo.
		"Service Manager": "CR",
		"Sales Executive": "CR",
		"Reception Executive": "CR",
		"Store Keeper": "CR",
		"Technician": "R",
	},
	"Sales Person": {
		"A3 Retail Admin": "R",
		"Branch Manager": "R",
		"Sales Executive": "R",
		"Accounts Manager": "R",
	},
	"Warehouse": {
		"A3 Retail Admin": "R",
		"Branch Manager": "R",
		"Service Manager": "R",
		"Sales Executive": "R",
		"Reception Executive": "R",
		"Store Keeper": "R",
		"Technician": "R",
	},
	# Every screen in the branch app is scoped to a branch, and a report that
	# carries a Branch column has its rows filtered against this permission —
	# so the people who work at a branch have to be able to read it.
	"Branch": {
		"A3 Retail Admin": "CRUD",
		"Branch Manager": "R",
		"Service Manager": "R",
		"Sales Executive": "R",
		"Reception Executive": "R",
		"Technician": "R",
		"Store Keeper": "R",
		"Accounts Manager": "R",
		"Accounts Executive": "R",
		"Telecaller": "R",
		"Helpdesk Agent": "R",
		"Auditor": "R",
	},
	"Device Model": {
		"A3 Retail Admin": "CRUD",
		"Service Manager": "CRUD",
		"Reception Executive": "CRU",
		"Sales Executive": "R",
		"Technician": "R",
		# A shop services models it never sold. Whoever is standing at the
		# counter has to be able to name one, and in a one-desk branch that is
		# the manager.
		"Branch Manager": "CRU",
	},
	# ------------------------------------------------------------------ sales
	"Sales Invoice": {
		"A3 Retail Admin": "CRUDS",
		"Branch Manager": "CRUDS",
		# The bench bills the repair it finished. `create_sales_invoice` writes
		# and submits the document with permissions bypassed — pricing a service
		# invoice reads income accounts a technician is deliberately not shown
		# (scope 11.1) — so `create` here is the whole gate, and without it
		# Generate Invoice belonged to the admin account alone.
		"Service Manager": "CRU",
		"Technician": "CR",
		"Sales Executive": "CRUS",
		"Reception Executive": "CRUS",
		"Accounts Manager": "CRUDS",
		"Accounts Executive": "CRU",
		"Auditor": "R",
	},
	"POS Invoice": {
		"A3 Retail Admin": "CRUDS",
		"Branch Manager": "CRUDS",
		"Sales Executive": "CRUS",
		"Reception Executive": "CRUS",
		"Accounts Manager": "CRUDS",
	},
	# Pricing an invoice (`set_missing_values`) makes ERPNext list the POS Profiles
	# the user may see, so whoever can raise a Sales Invoice needs at least select
	# on it, or the counter and service billing fail on checkout. Select, not read:
	# the profile carries income accounts shop-floor staff are not meant to open.
	"POS Profile": {
		"A3 Retail Admin": "L",
		"Branch Manager": "L",
		"Sales Executive": "L",
		"Reception Executive": "L",
		"Accounts Executive": "L",
		# A repair is billed from the service counter, so the two roles that
		# finish one need the same select the sales counter has. Without it a
		# technician closing their own job card is told the account "does not
		# have doctype access" at the moment of checkout, which reads as the
		# bill being refused.
		"Service Manager": "L",
		"Technician": "L",
	},
	"Customer": {
		"A3 Retail Admin": "CRUD",
		"Branch Manager": "CRUD",
		"Service Manager": "R",
		"Sales Executive": "CRU",
		"Reception Executive": "CRU",
		"Technician": "R",
		"Accounts Manager": "R",
		"Telecaller": "RU",
		"Helpdesk Agent": "RU",
	},
	# Create is open to the counter because stock arrives before the catalogue
	# knows about it — a distributor drops off a phone launched last week and the
	# purchase cannot be recorded without an Item. The screens only offer "add
	# new" after a search has come back empty, which is the guard against the same
	# charger appearing under four names.
	# Same reasoning: a branch that can add an item can correct its name, HSN or
	# barcode. The Store Keeper already could, and the mismatch meant a typo had
	# to go to head office.
	"Item": {
		"A3 Retail Admin": "CRUD",
		"Branch Manager": "CRU",
		"Service Manager": "CRU",
		"Sales Executive": "CRU",
		"Reception Executive": "R",
		"Technician": "R",
		"Store Keeper": "CRU",
		"Accounts Manager": "R",
		# On the report role list for Brand Wise Stock and Item Stock Card, and
		# a report is refused unless the reader also holds it on the doctype.
		"Auditor": "R",
	},
	# Scope 11.1 keeps the chart of accounts away from the shop floor — but
	# pricing an invoice makes ERPNext resolve the customer's receivable account,
	# and it checks `select` when that is all the role holds. Select-only lets the
	# sale go through without opening a single account to a branch user.
	"Account": {
		"Branch Manager": "L",
		"Service Manager": "L",
		"Sales Executive": "L",
		"Reception Executive": "L",
		"Store Keeper": "L",
	},
	# Select-only, for the same reason as Account. ERPNext 15.122 made
	# `get_taxes_and_charges` and `get_default_taxes_and_charges` demand `select`
	# on the tax master, and India Compliance calls them while it works out GST
	# for the party — so simply putting a customer on a bill now touches these.
	# Without it the counter is refused with a bare "Not permitted" and cannot
	# hold or complete a sale at all.
	#
	# Granted to A3 Branch Staff rather than to the selling roles: it is the one
	# role every portal user holds, and the technicians raising service bills
	# have no selling role to hang it on. Nobody at a branch opens these
	# templates — they only ever need to be referenced.
	"Sales Taxes and Charges Template": {"A3 Branch Staff": "L"},
	"Purchase Taxes and Charges Template": {"A3 Branch Staff": "L"},
	# The counter captures the delivery address with the customer (scope 2.1).
	"Address": {
		"A3 Retail Admin": "CRUD",
		"Branch Manager": "CRU",
		"Service Manager": "CRU",
		"Sales Executive": "CRU",
		"Reception Executive": "CRU",
		"Accounts Manager": "CRUD",
		"Telecaller": "R",
	},
	"Contact": {
		"A3 Retail Admin": "CRUD",
		"Branch Manager": "CRU",
		"Sales Executive": "CRU",
		"Reception Executive": "CRU",
		"Telecaller": "R",
	},
	# Submitting an invoice for a serialised phone makes ERPNext create the
	# bundle that records which handset left the shop.
	"Serial and Batch Bundle": {
		"A3 Retail Admin": "CRUDS",
		"Branch Manager": "CRUDS",
		"Service Manager": "CRUDS",
		"Sales Executive": "CRUS",
		"Reception Executive": "CRUS",
		"Store Keeper": "CRUDS",
		"Accounts Manager": "R",
	},
	# A counter cannot bill a phone without reading its IMEI, and cannot take one
	# in for repair without finding it (scope 2.2, step 12 P1).
	"Serial No": {
		"A3 Retail Admin": "CRUD",
		"Branch Manager": "CRU",
		"Service Manager": "CRU",
		"Sales Executive": "RU",
		"Reception Executive": "RU",
		"Technician": "R",
		"Store Keeper": "CRUD",
		"Accounts Manager": "R",
		"Auditor": "R",
	},
	"Seasonal Offer Campaign": {
		"A3 Retail Admin": "CRUDS",
		"Branch Manager": "CR",
		"Sales Executive": "R",
		"Reception Executive": "R",
		"Accounts Manager": "R",
		"Telecaller": "R",
	},
	"Device Exchange": {
		"A3 Retail Admin": "CRUDS",
		"Branch Manager": "CRUDS",
		"Sales Executive": "CRU",
		"Reception Executive": "CRU",
		"Accounts Manager": "R",
	},
	# -------------------------------------------------------------- inventory
	"Stock Entry": {
		"A3 Retail Admin": "CRUDS",
		"Branch Manager": "CRUDS",
		"Service Manager": "R",
		"Reception Executive": "R",
		"Technician": "CRUDS",
		# Scope 13.2 shows "–" for Store Keeper here, which contradicts the
		# Stock Request row and the role description ("stock entries, transfers,
		# receipts"). Granted deliberately — a store keeper who cannot post a
		# transfer cannot do the job.
		"Store Keeper": "CRUDS",
		# The counters move stock between the shops constantly — a handset is
		# carried across for a customer waiting at the other branch — and
		# routing every one of those through a manager was slower than the
		# shops actually work. Without this a technician could post a transfer
		# and the person at the counter could not, which is backwards. The
		# ask-and-approve path is still there in Stock Request for a branch
		# that wants to request rather than take.
		"Sales Executive": "CRUDS",
		"Accounts Manager": "R",
	},
	"Stock Request": {
		"A3 Retail Admin": "CRUDS",
		"Branch Manager": "CRUDS",
		"Service Manager": "CRU",
		"Sales Executive": "CRU",
		"Reception Executive": "CRU",
		"Technician": "CRU",
		"Store Keeper": "CRUDS",
	},
	"Stock Damage Report": {
		"A3 Retail Admin": "CRUDS",
		"Branch Manager": "CRUS",
		"Service Manager": "R",
		"Technician": "CR",
		"Store Keeper": "CRU",
		"Accounts Manager": "R",
	},
	"Demurrage Charge": {
		"A3 Retail Admin": "CRUDS",
		"Branch Manager": "CRU",
		"Accounts Manager": "CRUDS",
		"Store Keeper": "R",
	},
	# ---------------------------------------------------------------- finance
	"Branch Expense": {
		"A3 Retail Admin": "CRUDS",
		"Accounts Manager": "CRUDS",
		"Branch Manager": "CRUS",
		"Service Manager": "CRUS",
		"Sales Executive": "CR",
		"Reception Executive": "CR",
		"Store Keeper": "CR",
	},
	"EMI Application": {
		"A3 Retail Admin": "CRUDS",
		"Branch Manager": "CRUDS",
		"Sales Executive": "CRU",
		"EMI Coordinator": "CRUDS",
		"Reception Executive": "R",
		"Accounts Manager": "R",
	},
	"Finance Partner": {
		"A3 Retail Admin": "CRUD",
		"EMI Coordinator": "R",
		"Accounts Manager": "CRUD",
		"Sales Executive": "R",
	},
	"EMI Scheme": {
		"A3 Retail Admin": "CRUD",
		"EMI Coordinator": "CRU",
		"Sales Executive": "R",
		"Branch Manager": "R",
	},
	"Financier Settlement": {
		"A3 Retail Admin": "CRUDS",
		"Accounts Manager": "CRUDS",
		"EMI Coordinator": "R",
		# A branch manager is answerable for the money a financier still owes on
		# sales their counter made, so they read the settlement — Accounts still
		# owns keying the bank credit in and posting it.
		"Branch Manager": "R",
	},
	# --------------------------------------------------------------- warranty
	"Warranty Registration": {
		"A3 Retail Admin": "CRUDS",
		"Branch Manager": "R",
		"Service Manager": "RU",
		"Sales Executive": "R",
		"Reception Executive": "R",
		"Technician": "R",
		"Accounts Manager": "R",
		"Telecaller": "R",
	},
	"Extended Warranty Plan": {
		"A3 Retail Admin": "CRUD",
		"Service Manager": "R",
		"Sales Executive": "R",
		"Branch Manager": "R",
		"Reception Executive": "R",
	},
	"OEM Warranty Return": {
		"A3 Retail Admin": "CRUDS",
		"Service Manager": "CRUDS",
		# The person who hands a customer a replacement part is the one who knows
		# the old one failed, so they log it for the supplier.
		"Branch Manager": "CRU",
		"Store Keeper": "CRU",
		"Accounts Manager": "R",
	},
	# -------------------------------------------------------------------- crm
	"Branch Visit Log": {
		"A3 Retail Admin": "CRUD",
		"Branch Manager": "CRUD",
		"Service Manager": "R",
		"Sales Executive": "CRUD",
		"Reception Executive": "CRUD",
		"Telecaller": "R",
	},
	"Customer Feedback": {
		"A3 Retail Admin": "CRUD",
		"Branch Manager": "CRU",
		"Service Manager": "R",
		"Helpdesk Agent": "CRUD",
		"Telecaller": "CRU",
		"Reception Executive": "CRU",
	},
	"Issue": {
		"A3 Retail Admin": "CRUD",
		"Branch Manager": "CRUD",
		"Service Manager": "CRUD",
		"Sales Executive": "R",
		"Reception Executive": "CRU",
		"Technician": "R",
		"Helpdesk Agent": "CRU",
	},
	"Call Task": {
		"A3 Retail Admin": "CRUD",
		"Branch Manager": "R",
		"Telecaller": "CRU",
		"Helpdesk Agent": "R",
	},
	"Telecalling Campaign": {
		"A3 Retail Admin": "CRUD",
		"Branch Manager": "R",
		"Telecaller": "R",
	},
	# --------------------------------------------------------------- logistics
	"Courier Dispatch": {
		"A3 Retail Admin": "CRUDS",
		"Branch Manager": "CRUDS",
		"Service Manager": "CRU",
		"Store Keeper": "CRUS",
		"Reception Executive": "CRU",
		"Accounts Manager": "R",
	},
	# --------------------------------------------------------------- accounts
	"Journal Entry": {
		"A3 Retail Admin": "CRUDS",
		# Petty cash is recorded at the counter — around sixty entries a month in
		# a shop this size. The branch app is the only route these roles have:
		# they are Website Users, so ERPNext's own journal screen stays shut, and
		# `api.expenses` is the one endpoint that posts on their behalf.
		"Branch Manager": "CRS",
		"Sales Executive": "CRS",
		"Store Keeper": "CRS",
		"Accounts Manager": "CRUDS",
		"Accounts Executive": "CRU",
		"Auditor": "R",
	},
	# A distributor's rep walks into the branch with stock and a bill, so the
	# purchase is recorded where the goods arrive. The branches run on shared till
	# logins, so the counter role needs it too — the same reasoning as petty cash
	# above. `api.purchases` is the only route: these are Website Users, so
	# ERPNext's own purchase screens stay shut, and nothing here can amend or
	# delete a bill once it is in.
	"Purchase Invoice": {
		"A3 Retail Admin": "CRUDS",
		"Branch Manager": "CRS",
		"Store Keeper": "CRS",
		"Sales Executive": "CRS",
		"Accounts Manager": "CRUDS",
		"Accounts Executive": "CRU",
		"Auditor": "R",
	},
	# Write, because a distributor's details are corrected by whoever is standing
	# in front of them — a wrong GSTIN on a supplier is a wrong purchase return.
	# The roles that may add one may fix one.
	"Supplier": {
		"A3 Retail Admin": "CRUD",
		"Branch Manager": "CRU",
		"Store Keeper": "CRU",
		"Sales Executive": "CRU",
		"Accounts Manager": "CRUD",
		"Accounts Executive": "CRU",
		"Auditor": "R",
	},
	"Payment Entry": {
		"A3 Retail Admin": "CRUDS",
		# A manager who is standing at the counter takes the advance the counter
		# takes. Keeping this at read meant a one-desk branch could not book a
		# repair in at all — the ledger itself stays closed to them (11.1).
		"Branch Manager": "CRUS",
		"Reception Executive": "CRUS",
		# Paying the rep on the spot is part of recording the purchase.
		"Store Keeper": "CRS",
		"Sales Executive": "CRS",
		"Accounts Manager": "CRUDS",
		"Accounts Executive": "CRU",
		"Auditor": "R",
	},
	# --------------------------------------------------------------------- hr
	"Incentive Calculation Run": {
		"A3 Retail Admin": "CRUDS",
		"Branch Manager": "R",
		"Accounts Manager": "R",
		"HR Manager": "CRUDS",
	},
	"Employee Incentive Scheme": {
		"A3 Retail Admin": "CRUD",
		"HR Manager": "CRUD",
		"Branch Manager": "R",
		"Accounts Manager": "R",
	},
	"Asset": {
		"A3 Retail Admin": "CRUDS",
		"Branch Manager": "R",
		"Service Manager": "R",
		"Technician": "R",
		"Store Keeper": "R",
		"Accounts Manager": "R",
		"HR Manager": "CRUDS",
	},
	# ------------------------------------------------------------ operations
	"Branch Profile": {
		"A3 Retail Admin": "CRUD",
		"Branch Manager": "R",
		"Service Manager": "R",
		"Sales Executive": "R",
		"Reception Executive": "R",
		"Store Keeper": "R",
		"Accounts Manager": "R",
		"HR Manager": "R",
		"Technician": "R",
	},
}

# Roles that get level-1 read on cost/margin fields (scope 13.5 field masking).
PERMLEVEL_1_READERS = ("A3 Retail Admin", "Branch Manager", "Accounts Manager")

# Doctypes carrying permlevel-1 fields.
PERMLEVEL_1_DOCTYPES = (
	"Service Job Card",
	"Job Card Labour",
	"Job Card Part",
	"EMI Application",
	"Stock Damage Report",
	"Stock Damage Item",
	"Stock Request Item",
	"Item",
	"Extended Warranty Plan",
)


def run(verbose: bool = False):
	"""Apply the whole matrix. Doctypes that do not exist yet are skipped."""
	applied = 0
	for doctype, roles in PERMISSION_MATRIX.items():
		if not frappe.db.exists("DocType", doctype):
			continue
		for role, flags in roles.items():
			if not frappe.db.exists("Role", role):
				continue
			_apply(doctype, role, flags)
			applied += 1

	_apply_permlevel_one()
	frappe.clear_cache()
	if verbose:
		print(f"applied {applied} role permissions")
	return applied


def _apply(doctype: str, role: str, flags: str, permlevel: int = 0):
	"""Grant exactly `flags` to `role` on `doctype` (never revokes other roles)."""
	if not frappe.db.exists("Custom DocPerm", {"parent": doctype, "role": role, "permlevel": permlevel}):
		add_permission(doctype, role, permlevel)

	wanted = set()
	for flag in flags.upper():
		wanted.update(PTYPE_MAP.get(flag, ()))

	# Read is implied by every other permission — but not by select, which exists
	# precisely to let a role reference a record it may not open.
	if wanted - {"select"}:
		wanted.add("read")

	for ptype in ("read", "write", "create", "delete", "submit", "cancel", "amend", "select"):
		value = 1 if ptype in wanted else 0
		update_permission_property(doctype, role, permlevel, ptype, value, validate=False)

	desk = 1 if wanted - {"select"} else 0
	for ptype in ("report", "export", "print", "email", "share"):
		update_permission_property(doctype, role, permlevel, ptype, desk, validate=False)


def _apply_permlevel_one():
	"""Only managers read cost fields; everyone else sees them blank (scope 13.5)."""
	for doctype in PERMLEVEL_1_DOCTYPES:
		if not frappe.db.exists("DocType", doctype):
			continue
		for role in PERMLEVEL_1_READERS:
			if not frappe.db.exists("Role", role):
				continue
			_apply(doctype, role, "RU", permlevel=1)
