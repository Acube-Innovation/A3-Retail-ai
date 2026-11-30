// Copyright (c) 2026, Acube Innovations Pvt Ltd and contributors
// Written by a3_retail.setup.book_reports from utils/book_reports.py.
frappe.query_reports["Party Wise Outstanding"] = {
	filters: [
		{ fieldname: "to_date", label: __("As On"), fieldtype: "Date", default: frappe.datetime.get_today(), reqd: 1 },
		{ fieldname: "show", label: __("Show"), fieldtype: "Select", options: "All\nTo Collect\nTo Pay", default: "All" },
		{ fieldname: "customer_group", label: __("Party Category"), fieldtype: "Link", options: "Customer Group" },
		{ fieldname: "branch", label: __("Branch"), fieldtype: "Link", options: "Branch" },
	],
};
