// Copyright (c) 2026, Acube Innovations Pvt Ltd and contributors
// Written by a3_retail.setup.book_reports from utils/book_reports.py.
frappe.query_reports["Rate List"] = {
	filters: [
		{ fieldname: "item_group", label: __("Category"), fieldtype: "Link", options: "Item Group" },
	],
};
