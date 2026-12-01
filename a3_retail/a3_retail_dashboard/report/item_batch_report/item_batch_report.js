// Copyright (c) 2026, Acube Innovations Pvt Ltd and contributors
// Written by a3_retail.setup.book_reports from utils/book_reports.py.
frappe.query_reports["Item Batch Report"] = {
	filters: [
		{ fieldname: "hide_out_of_stock", label: __("Hide out of stock batches"), fieldtype: "Check" },
		{ fieldname: "expiring_in_days", label: __("Items expiring in (days)"), fieldtype: "Int" },
	],
};
