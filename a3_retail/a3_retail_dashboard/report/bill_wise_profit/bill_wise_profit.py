# Copyright (c) 2026, Acube Innovations Pvt Ltd and contributors
# For license information, please see license.txt
"""Bill Wise Profit — What each bill sold for, what the goods cost, and what was left.

Declared in `a3_retail.utils.book_reports`; change it there."""

from a3_retail.utils.book_reports import execute_for


def execute(filters=None):
	return execute_for("Bill Wise Profit", filters)
