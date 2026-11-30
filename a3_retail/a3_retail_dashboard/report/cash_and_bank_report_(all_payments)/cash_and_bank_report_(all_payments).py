# Copyright (c) 2026, Acube Innovations Pvt Ltd and contributors
# For license information, please see license.txt
"""Cash and Bank Report (All Payments) — Every rupee into and out of the cash drawer and the banks.

Declared in `a3_retail.utils.book_reports`; change it there."""

from a3_retail.utils.book_reports import execute_for


def execute(filters=None):
	return execute_for("Cash and Bank Report (All Payments)", filters)
