# Copyright (c) 2026, Acube Innovations Pvt Ltd and contributors
# For license information, please see license.txt
"""Idempotent post-install / post-migrate defaults.

Everything here is safe to re-run: each block guards with `frappe.db.exists`.
Later steps append their own `_setup_*` function and call it from `run()`.
"""

import frappe
from frappe.utils import flt

# Transaction doctypes that must carry the Branch dimension (scope 1.1).
# ERPNext's Accounting Dimension Detail is keyed by *company*, not by doctype, so
# per-doctype enforcement is done by our own branch-stamping hooks; this list is
# what those hooks iterate over.
BRANCH_DIMENSION_DOCTYPES = [
	"Sales Invoice",
	"Purchase Invoice",
	"Journal Entry",
	"Payment Entry",
	"Stock Entry",
	"Delivery Note",
	"Purchase Receipt",
	"Sales Order",
	"Purchase Order",
	"Expense Claim",
	"Material Request",
	"POS Invoice",
	"Stock Reconciliation",
]


def run():
	"""Entry point called from after_install and after_migrate."""
	from a3_retail.setup import (
		accounts,
		custom_fields,
		dashboards,
		helpdesk,
		hr,
		permissions,
		print_formats,
		reports,
		staff_portal,
		tax,
		whatsapp_templates,
	)

	custom_fields.run()
	_setup_settings_defaults()
	_setup_system_settings()
	_setup_accounting_dimension()
	accounts.run()
	tax.run()
	helpdesk.run()
	hr.run()
	print_formats.run()
	dashboards.run()
	reports.run()
	staff_portal.ensure_role()
	staff_portal.close_desk_for_branch_roles()
	# The message catalogue is part of the app, not something a site collects
	# by hand. It was not seeded here before, so a restored backup came back
	# with no templates at all and every send failed on "no template name".
	whatsapp_templates.ensure_templates()
	permissions.run()
	frappe.db.commit()


def _setup_settings_defaults():
	"""Seed A3 Retail Settings the first time it is materialised."""
	settings = frappe.get_single("A3 Retail Settings")

	if not settings.default_company:
		company = frappe.db.get_single_value("Global Defaults", "default_company")
		if company:
			settings.default_company = company

	if not settings.get("ew_reminder_days"):
		for days, description in ((30, "First renewal nudge"), (15, "Second nudge"), (7, "Last chance"), (-7, "Win-back after expiry")):
			settings.append("ew_reminder_days", {"days_before": days, "description": description})

	if not settings.get("allow_imei_override_roles"):
		settings.append("allow_imei_override_roles", {"role": "A3 Retail Admin"})

	if not settings.get("allow_discount_roles"):
		settings.append("allow_discount_roles", {"role": "Branch Manager"})

	settings.flags.ignore_permissions = True
	settings.flags.ignore_mandatory = True
	settings.save(ignore_permissions=True)


def _setup_system_settings():
	"""Branch isolation relies on strict user permissions (scope 13.5)."""
	if not frappe.db.get_single_value("System Settings", "apply_strict_user_permissions"):
		frappe.db.set_single_value("System Settings", "apply_strict_user_permissions", 1)

	# A free-item pricing rule (scope 2.3 offers) appends a line for an item the
	# customer may also have bought, so the same item legitimately appears twice.
	if not frappe.db.get_single_value("Selling Settings", "allow_multiple_items"):
		frappe.db.set_single_value("Selling Settings", "allow_multiple_items", 1)

	# A service counter signs for goods before the distributor's bill arrives,
	# so the receipt is valued at what the item last cost and the bill puts the
	# real figure on it later. ERPNext stops that by default — it insists a bill
	# match the receipt it came from — which is precisely the thing this flow
	# cannot do. Warned rather than stopped, so a rate that changes for any
	# other reason is still noticed.
	if frappe.db.get_single_value("Buying Settings", "maintain_same_rate_action") != "Warn":
		frappe.db.set_single_value("Buying Settings", "maintain_same_rate_action", "Warn")

	# And the same reasoning for over-billing: a bill that comes to more than
	# the guess the goods were booked in at is the ordinary case, not a fraud.
	# A ceiling is still kept — a bill many times the provisional is a typo and
	# should be refused — but it cannot be the default nought.
	if flt(frappe.db.get_single_value("Accounts Settings", "over_billing_allowance")) < 100:
		frappe.db.set_single_value("Accounts Settings", "over_billing_allowance", 100)

	# Without this the stock stays valued at the guess for ever: the bill's real
	# cost would land in a difference account and the shelf would keep saying
	# the provisional. The whole point of receiving before billing is that the
	# bill, when it comes, is what the goods are worth.
	if not frappe.db.get_single_value(
			"Buying Settings", "set_landed_cost_based_on_purchase_invoice_rate"):
		frappe.db.set_single_value(
			"Buying Settings", "set_landed_cost_based_on_purchase_invoice_rate", 1)


def _setup_accounting_dimension():
	"""Create the Branch accounting dimension used for branch-wise P&L (ADR-01)."""
	if not frappe.db.exists("DocType", "Accounting Dimension"):
		return
	if not frappe.db.exists("DocType", "Branch"):
		return

	if frappe.db.exists("Accounting Dimension", {"document_type": "Branch"}):
		_refresh_dimension_details()
		return

	dimension = frappe.new_doc("Accounting Dimension")
	dimension.document_type = "Branch"
	dimension.label = "Branch"
	dimension.flags.ignore_permissions = True
	try:
		dimension.insert(ignore_permissions=True)
	except frappe.exceptions.DuplicateEntryError:
		pass
	except Exception:
		frappe.log_error(frappe.get_traceback(), "A3 Retail: could not create Branch dimension")
		return

	_refresh_dimension_details()


def _refresh_dimension_details():
	"""Give every Company a Branch dimension default row.

	`Accounting Dimension Detail` holds at most one row per company — ERPNext
	throws "Company added more than once" otherwise — so the row carries the
	company-wide default and the mandatory flags. Per-doctype coverage of the
	list in scope 1.1 is enforced by our branch-stamping hooks instead.
	"""
	name = frappe.db.get_value("Accounting Dimension", {"document_type": "Branch"}, "name")
	if not name:
		return

	dimension = frappe.get_doc("Accounting Dimension", name)
	existing = {row.company for row in dimension.get("dimension_defaults", [])}

	changed = False
	for company in frappe.get_all("Company", pluck="name"):
		if company in existing:
			continue
		dimension.append(
			"dimension_defaults",
			{
				"company": company,
				"reference_document": "Branch",
				"mandatory_for_bs": 0,
				# Turned on by setup.accounts once branch stamping is live (step 5),
				# so postings made before any Branch exists are not blocked.
				"mandatory_for_pl": 0,
			},
		)
		changed = True

	if changed:
		dimension.flags.ignore_permissions = True
		dimension.save(ignore_permissions=True)
