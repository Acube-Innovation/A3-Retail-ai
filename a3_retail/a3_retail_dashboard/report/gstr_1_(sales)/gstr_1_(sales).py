# Copyright (c) 2026, Acube Innovations Pvt Ltd and contributors
# For license information, please see license.txt
"""GSTR-1 (Sales) — Outward supplies, invoice by invoice, the way GSTR-1 asks for them.

Declared in `a3_retail.utils.book_reports`; change it there."""

from a3_retail.utils.book_reports import execute_for


def execute(filters=None):
	return execute_for("GSTR-1 (Sales)", filters)
