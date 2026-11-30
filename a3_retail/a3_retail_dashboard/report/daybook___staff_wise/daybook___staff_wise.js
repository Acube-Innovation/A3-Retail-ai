// Copyright (c) 2026, Acube Innovations Pvt Ltd and contributors
// Written by a3_retail.setup.book_reports from utils/book_reports.py.
frappe.query_reports["Daybook - Staff Wise"] = {
	filters: [
		{ fieldname: "from_date", label: __("From Date"), fieldtype: "Date", default: frappe.datetime.week_start(), reqd: 1 },
		{ fieldname: "to_date", label: __("To Date"), fieldtype: "Date", default: frappe.datetime.get_today(), reqd: 1 },
		{ fieldname: "staff", label: __("Staff"), fieldtype: "Link", options: "User" },
		{ fieldname: "transaction_type", label: __("Transaction Type"), fieldtype: "Select", options: "Sales Invoices\nSales Return\nPurchase\nPurchase Return\nPayment In\nPayment Out\nExpense" },
		{ fieldname: "branch", label: __("Branch"), fieldtype: "Link", options: "Branch" },
	],
};
