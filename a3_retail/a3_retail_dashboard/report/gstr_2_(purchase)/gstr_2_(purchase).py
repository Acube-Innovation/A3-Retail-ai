# Copyright (c) 2026, Acube Innovations Pvt Ltd and contributors
# For license information, please see license.txt
"""GSTR-2 (Purchase) — Inward supplies, bill by bill, with the supplier's own number.

Declared in `a3_retail.utils.book_reports`; change it there."""

from a3_retail.utils.book_reports import execute_for


def execute(filters=None):
	return execute_for("GSTR-2 (Purchase)", filters)
