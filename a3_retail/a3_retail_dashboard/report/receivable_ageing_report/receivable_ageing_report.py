# Copyright (c) 2026, Acube Innovations Pvt Ltd and contributors
# For license information, please see license.txt
"""Receivable Ageing Report — What customers owe, by how late it is.

Declared in `a3_retail.utils.book_reports`; change it there."""

from a3_retail.utils.book_reports import execute_for


def execute(filters=None):
	return execute_for("Receivable Ageing Report", filters)
