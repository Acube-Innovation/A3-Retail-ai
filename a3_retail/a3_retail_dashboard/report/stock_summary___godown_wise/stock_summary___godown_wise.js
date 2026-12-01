// Copyright (c) 2026, Acube Innovations Pvt Ltd and contributors
// Written by a3_retail.setup.book_reports from utils/book_reports.py.
frappe.query_reports["Stock Summary - Godown wise"] = {
	filters: [
		{ fieldname: "warehouse", label: __("Godown"), fieldtype: "Link", options: "Warehouse" },
		{ fieldname: "item_group", label: __("Category"), fieldtype: "Link", options: "Item Group" },
		{ fieldname: "branch", label: __("Branch"), fieldtype: "Link", options: "Branch" },
	],
};
