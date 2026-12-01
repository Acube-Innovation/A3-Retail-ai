// Copyright (c) 2026, Acube Innovations Pvt Ltd and contributors
// Written by a3_retail.setup.book_reports from utils/book_reports.py.
frappe.query_reports["Receivable Ageing Report"] = {
	filters: [
		{ fieldname: "to_date", label: __("As On"), fieldtype: "Date", default: frappe.datetime.get_today(), reqd: 1 },
		{ fieldname: "party", label: __("Party"), fieldtype: "Data" },
		{ fieldname: "branch", label: __("Branch"), fieldtype: "Link", options: "Branch" },
	],
};
