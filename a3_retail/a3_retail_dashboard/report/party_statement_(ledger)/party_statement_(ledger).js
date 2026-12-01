// Copyright (c) 2026, Acube Innovations Pvt Ltd and contributors
// Written by a3_retail.setup.book_reports from utils/book_reports.py.
frappe.query_reports["Party Statement (Ledger)"] = {
	filters: [
		{ fieldname: "party_type", label: __("Party Type"), fieldtype: "Select", options: "Customer\nSupplier", default: "Customer" },
		{ fieldname: "party", label: __("Party"), fieldtype: "Data", reqd: 1 },
		{ fieldname: "from_date", label: __("From Date"), fieldtype: "Date", default: frappe.datetime.week_start(), reqd: 1 },
		{ fieldname: "to_date", label: __("To Date"), fieldtype: "Date", default: frappe.datetime.get_today(), reqd: 1 },
		{ fieldname: "branch", label: __("Branch"), fieldtype: "Link", options: "Branch" },
	],
};
