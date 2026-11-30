# Copyright (c) 2026, Acube Innovations Pvt Ltd and contributors
# For license information, please see license.txt
"""GST Purchase (With HSN) — Every purchased line with its HSN code and tax.

Declared in `a3_retail.utils.book_reports`; change it there."""

from a3_retail.utils.book_reports import execute_for


def execute(filters=None):
	return execute_for("GST Purchase (With HSN)", filters)
