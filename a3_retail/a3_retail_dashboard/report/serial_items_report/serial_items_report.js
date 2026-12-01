// Copyright (c) 2026, Acube Innovations Pvt Ltd and contributors
// Written by a3_retail.setup.book_reports from utils/book_reports.py.
frappe.query_reports["Serial Items Report"] = {
	filters: [
		{ fieldname: "item_code", label: __("Item"), fieldtype: "Link", options: "Item" },
		{ fieldname: "item_group", label: __("Category"), fieldtype: "Link", options: "Item Group" },
		{ fieldname: "status", label: __("Status"), fieldtype: "Select", options: "Active\nDelivered\nInactive" },
		{ fieldname: "branch", label: __("Branch"), fieldtype: "Link", options: "Branch" },
	],
};
