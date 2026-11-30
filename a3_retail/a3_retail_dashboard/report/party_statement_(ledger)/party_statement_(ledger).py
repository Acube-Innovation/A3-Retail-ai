# Copyright (c) 2026, Acube Innovations Pvt Ltd and contributors
# For license information, please see license.txt
"""Party Statement (Ledger) — One party's account: every bill and every payment, with the running balance.

Declared in `a3_retail.utils.book_reports`; change it there."""

from a3_retail.utils.book_reports import execute_for


def execute(filters=None):
	return execute_for("Party Statement (Ledger)", filters)
