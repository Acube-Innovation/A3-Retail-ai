app_name = "a3_retail"
app_title = "A3 Retail"
app_publisher = "Acube Innovations Pvt Ltd"
app_description = "Mobile retail and service chain management for ERPNext"
app_email = "saaspurchases@acube.co"
app_license = "mit"

# What this app cannot run without.
#
# erpnext: Customer, Item, Sales Invoice, Employee, Branch, Warehouse — the
#   ledgers this whole app is a layer over.
# india_compliance: GST accounts, HSN on Item, state codes, RCM. A shop billing
#   in Kerala is not optional about GST.
# hrms: Attendance, Employee Checkin, Shift Type, Payroll — the attendance
#   geofence (scope 10.1) and the incentive payouts.
#
# The setup modules still skip whatever is missing rather than throwing, so an
# app removed after installation degrades instead of breaking migrate.
# Named by app, not by repository: `frappe.installer.parse_app_name` turns
# "resilient-tech/india-compliance" into the repo name "india-compliance", and
# the app it installs is called "india_compliance". A bare app name is matched
# directly and is what actually works.
required_apps = ["frappe/erpnext", "india_compliance", "frappe/hrms"]

# Modules owned by this app. `modules.txt` is the list Frappe reads; this one is
# for code that needs to scope a query to what the app owns.
A3_MODULES = [
	"A3 Retail Service",
	"A3 Retail Sales",
	"A3 Retail Finance",
	"A3 Retail Warranty",
	"A3 Retail Communication",
	"A3 Retail Operations",
	"A3 Retail Dashboard",
]

# ---------------------------------------------------------------------------
# Includes
# ---------------------------------------------------------------------------
app_include_css = "/assets/a3_retail/css/a3_retail.css"
# Only the customer portal pages extend ERPNext's web template. The branch app
# under /retail is a standalone document and loads its own assets.
web_include_css = "/assets/a3_retail/css/a3_portal.css"
app_include_js = [
	"/assets/a3_retail/js/a3_retail.js",
	# POS is not a Form; the bundle patches cur_pos in place (scope 2.2).
	"/assets/a3_retail/js/pos_extension.js",
]

# Desk forms this app adds to. The counter never sees these; they are for the
# manager correcting something that has already been posted.
doctype_js = {
	"Stock Entry": "public/js/stock_entry.js",
}

# ---------------------------------------------------------------------------
# Installation
# ---------------------------------------------------------------------------
before_install = "a3_retail.install.before_install"
after_install = "a3_retail.install.after_install"
after_migrate = "a3_retail.install.after_migrate"
before_tests = "a3_retail.install.before_tests"

# ---------------------------------------------------------------------------
# Fixtures — deliberately none.
#
# Every customisation this app owns is *built* by a `setup/` module on install
# and again on every migrate: custom fields by `setup.custom_fields`, print
# formats, styles and letter heads by `setup.print_formats`, cards, charts and
# the workspace by `setup.dashboards`, scheduled reports by `setup.reports`,
# roles by `install.create_roles`, permissions by `setup.permissions`.
#
# Exporting the same records as fixtures would give every one of them two
# sources that drift apart, and two of them are tenant-shaped: the letter heads
# are generated per Branch Profile and the Auto Email Reports carry a site's own
# recipients, so a fixture export from a developer's site would ship one shop's
# branches to another shop. If a future customisation genuinely cannot be built
# in code, add it here with a comment saying why.
# ---------------------------------------------------------------------------

# ---------------------------------------------------------------------------
# Permissions — branch isolation on list views and reports.
# ---------------------------------------------------------------------------
permission_query_conditions = {
	"Branch Profile": "a3_retail.utils.permissions.branch_profile_query",
	"Service Job Card": "a3_retail.utils.permissions.service_job_card_query",
	"Service Estimate": "a3_retail.utils.permissions.service_estimate_query",
	"Technician Profile": "a3_retail.utils.permissions.technician_profile_query",
	"Stock Request": "a3_retail.utils.permissions.stock_request_query",
	"Stock Damage Report": "a3_retail.utils.permissions.stock_damage_report_query",
	"Demurrage Charge": "a3_retail.utils.permissions.demurrage_charge_query",
	"Device Exchange": "a3_retail.utils.permissions.device_exchange_query",
	"EMI Application": "a3_retail.utils.permissions.emi_application_query",
	"Warranty Registration": "a3_retail.utils.permissions.warranty_registration_query",
	"OEM Warranty Return": "a3_retail.utils.permissions.oem_warranty_return_query",
	"Branch Visit Log": "a3_retail.utils.permissions.branch_visit_log_query",
	"Customer Feedback": "a3_retail.utils.permissions.customer_feedback_query",
	"Call Task": "a3_retail.utils.permissions.call_task_query",
	"Courier Dispatch": "a3_retail.utils.permissions.courier_dispatch_query",
	"Incentive Calculation Run": "a3_retail.utils.permissions.incentive_calculation_run_query",
	"WhatsApp Message Log": "a3_retail.utils.permissions.whatsapp_message_log_query",
}

# ---------------------------------------------------------------------------
# Document events
# ---------------------------------------------------------------------------
doc_events = {
	# The communication engine listens to everything; it exits immediately when
	# no rule matches the doctype/trigger pair (scope 9.6).
	"*": {
		"before_print": "a3_retail.setup.print_formats.apply_branch_letter_head",
		"after_insert": "a3_retail.communication.engine.handle",
		"on_submit": "a3_retail.communication.engine.handle",
		"on_update": "a3_retail.communication.engine.handle",
		"on_update_after_submit": "a3_retail.communication.engine.handle",
		"on_cancel": "a3_retail.communication.engine.handle",
	},
	"Employee": {
		"validate": "a3_retail.hr.assets.block_exit_with_assets",
		"on_update": "a3_retail.overrides.employee.on_update",
		"on_trash": "a3_retail.overrides.employee.on_trash",
	},
	# HR, attendance and asset custody (scope 10.1, 10.3).
	"Employee Checkin": {
		"validate": "a3_retail.hr.attendance.validate_checkin",
	},
	"Attendance": {
		"validate": "a3_retail.hr.attendance.stamp_attendance_branch",
	},
	"Asset Movement": {
		"on_submit": "a3_retail.hr.assets.sync_custody",
		"on_cancel": "a3_retail.hr.assets.clear_custody",
	},
	"Service Job Card": {
		"on_update_after_submit": [
			"a3_retail.a3_retail_operations.doctype.courier_dispatch.courier_dispatch.auto_draft_for_job_card",
			"a3_retail.api.dashboard.notify",
			"a3_retail.api.payments.request_on_ready_for_delivery",
		],
		"on_submit": "a3_retail.api.dashboard.notify",
	},
	"Branch Visit Log": {"after_insert": "a3_retail.api.dashboard.notify"},
	"Serial No": {
		"before_insert": "a3_retail.overrides.serial_no.before_insert",
		"validate": "a3_retail.overrides.serial_no.validate",
	},
	"Customer": {
		"validate": "a3_retail.api.customer.validate_customer",
	},
	# Filing an item under USED MOBILE is what puts it under the margin scheme.
	"Item": {"validate": "a3_retail.utils.used.mark_used_item"},
	# Branch stamping for the accounting dimension (scope 1.1, 11.1).
	"Sales Invoice": {
		"before_naming": "a3_retail.utils.mbb_series.apply",
		# Amendments only: reached because Document Naming Settings routes this
		# doctype's amendments to Default Naming instead of stamping "-1" at
		# seventeen-plus characters. See `mbb_series.autoname`.
		"autoname": "a3_retail.utils.mbb_series.autoname",
		"before_validate": "a3_retail.overrides.transactions.stamp_branch",
		"validate": [
			"a3_retail.overrides.transactions.apply_margin_scheme",
			"a3_retail.overrides.sales_invoice.validate",
			"a3_retail.a3_retail_finance.doctype.emi_application.emi_application.validate_emi_payment",
		],
		"on_submit": [
			"a3_retail.overrides.sales_invoice.on_submit",
			"a3_retail.api.dashboard.notify",
			"a3_retail.a3_retail_sales.doctype.seasonal_offer_campaign.seasonal_offer_campaign.track_offer_consumption",
			"a3_retail.a3_retail_finance.doctype.emi_application.emi_application.stamp_invoice_on_application",
			"a3_retail.a3_retail_warranty.doctype.warranty_registration.warranty_registration.register_from_invoice",
			"a3_retail.overrides.service_payment.from_invoice",
		],
		# Before anything is reversed, and before the amendment is written.
		"before_cancel": "a3_retail.overrides.sales_invoice.only_the_administrator_may_undo",
		"before_insert": "a3_retail.overrides.sales_invoice.only_the_administrator_may_amend",
		"on_cancel": [
			"a3_retail.overrides.sales_invoice.on_cancel",
			"a3_retail.a3_retail_finance.doctype.emi_application.emi_application.unstamp_invoice_on_application",
			"a3_retail.overrides.service_payment.from_invoice",
		],
		"on_update_after_submit": "a3_retail.overrides.service_payment.from_invoice",
	},
	"POS Invoice": {
		"before_validate": "a3_retail.overrides.transactions.stamp_branch",
		"validate": [
			"a3_retail.overrides.transactions.apply_margin_scheme",
			"a3_retail.overrides.sales_invoice.validate",
		],
		"on_submit": "a3_retail.overrides.sales_invoice.on_submit",
		"before_cancel": "a3_retail.overrides.sales_invoice.only_the_administrator_may_undo",
		"before_insert": "a3_retail.overrides.sales_invoice.only_the_administrator_may_amend",
		"on_cancel": "a3_retail.overrides.sales_invoice.on_cancel",
	},
	"Purchase Invoice": {
		"before_naming": "a3_retail.utils.mbb_series.apply",
		"before_validate": "a3_retail.overrides.transactions.stamp_branch",
	},
	"Journal Entry": {
		"before_validate": "a3_retail.overrides.transactions.stamp_branch",
		# Payroll's accrual JE carries one row per branch cost center (scope 10.1).
		"validate": "a3_retail.setup.hr.stamp_row_dimensions",
	},
	"Payment Entry": {
		"before_naming": "a3_retail.utils.mbb_series.apply",
		"before_validate": "a3_retail.overrides.transactions.stamp_branch",
		# A bill's outstanding is rewritten by the payment with `db_set`, which
		# fires nothing on the invoice — so the repair hears it from here.
		"on_submit": "a3_retail.overrides.service_payment.from_payment",
		"on_cancel": "a3_retail.overrides.service_payment.from_payment",
	},
	"Stock Entry": {"before_validate": "a3_retail.overrides.transactions.stamp_branch"},
	"Delivery Note": {"before_validate": "a3_retail.overrides.transactions.stamp_branch"},
	"Purchase Receipt": {"before_validate": "a3_retail.overrides.transactions.stamp_branch"},
	"Sales Order": {"before_validate": "a3_retail.overrides.transactions.stamp_branch"},
	"Purchase Order": {
		"before_naming": "a3_retail.utils.mbb_series.apply",
		"before_validate": "a3_retail.overrides.transactions.stamp_branch",
	},
	"Material Request": {"before_validate": "a3_retail.overrides.transactions.stamp_branch"},
}

# ---------------------------------------------------------------------------
# Website routes — customer portal (scope 13.1)
# ---------------------------------------------------------------------------
website_route_rules = [
	{"from_route": "/approve-estimate/<token>", "to_route": "approve_estimate"},
	{"from_route": "/track-service", "to_route": "track_service"},
	{"from_route": "/warranty/<token>", "to_route": "warranty_certificate"},
	{"from_route": "/feedback/<token>", "to_route": "feedback"},
	{"from_route": "/pay/<token>", "to_route": "pay_online"},
	{"from_route": "/invoice/<token>", "to_route": "invoice_download"},
]

# ---------------------------------------------------------------------------
# Scheduler
# ---------------------------------------------------------------------------
scheduler_events = {
	"hourly": [
		"a3_retail.a3_retail_service.doctype.service_job_card.service_job_card.flag_delayed_job_cards",
		"a3_retail.a3_retail_operations.doctype.courier_dispatch.courier_dispatch.scan_delayed_dispatches",
		"a3_retail.setup.helpdesk.escalate_breached_issues",
		"a3_retail.communication.engine.retry_failed_messages",
		"a3_retail.communication.engine.release_held_messages",
	],
	"daily": [
		"a3_retail.overrides.serial_no.recompute_warranty_state",
		"a3_retail.a3_retail_service.doctype.service_job_card.service_job_card.auto_close_delivered",
		"a3_retail.a3_retail_service.doctype.service_estimate.service_estimate.expire_stale_estimates",
		"a3_retail.api.portal.clear_expired_otps",
		"a3_retail.a3_retail_sales.doctype.seasonal_offer_campaign.seasonal_offer_campaign.refresh_campaign_statuses",
		"a3_retail.a3_retail_finance.doctype.emi_application.emi_application.nudge_stale_applications",
		"a3_retail.a3_retail_warranty.doctype.warranty_registration.warranty_registration.recompute_statuses",
		"a3_retail.a3_retail_warranty.doctype.warranty_registration.warranty_registration.send_renewal_reminders",
		"a3_retail.a3_retail_operations.doctype.demurrage_charge.demurrage_charge.raise_storage_charges",
		"a3_retail.a3_retail_communication.doctype.telecalling_campaign.telecalling_campaign.close_finished_campaigns",
		"a3_retail.communication.engine.run_date_based_rules",
		"a3_retail.hr.attendance.mark_absent_for_yesterday",
	],
	"weekly": [
		"a3_retail.a3_retail_warranty.doctype.oem_warranty_return.oem_warranty_return.flag_overdue_returns",
		"a3_retail.a3_retail_sales.doctype.stock_request.stock_request.flag_stuck_transfers",
		"a3_retail.a3_retail_operations.doctype.demurrage_charge.demurrage_charge.generate_dead_stock_todos",
		"a3_retail.hr.assets.calibration_reminders",
	],
	"cron": {},
}

# ---------------------------------------------------------------------------
# Jinja
# ---------------------------------------------------------------------------
jinja = {
	"methods": [
		"a3_retail.utils.imei.format_imei",
		# Everything a print format needs: QR codes, HSN summaries, branch strips.
		"a3_retail.print_helpers",
	],
}
