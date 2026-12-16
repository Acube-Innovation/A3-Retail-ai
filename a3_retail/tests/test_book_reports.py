# Copyright (c) 2026, Acube Innovations Pvt Ltd and contributors
# For license information, please see license.txt
"""The myBillBook-shaped reports, their shelves, their dates, and the owner's dashboard."""

import os

import frappe
from frappe.tests.utils import FrappeTestCase
from frappe.utils import flt

from a3_retail.utils import book_reports

# What myBillBook lists, shelf by shelf. Two are renamed where ERPNext already
# owns the name: its Balance Sheet is ours as "Balance Sheet Summary".
ON_THE_SHELVES = {
	"gst": 11, "transaction": 8, "item": 9, "party": 5,
}

DATE_SPANS = [
	"Today", "Yesterday", "This Week", "Last Week", "Last 7 Days", "This Month",
	"Previous Month", "Last 30 Days", "This Quarter", "Previous Quarter",
	"Current Fiscal Year", "Previous Fiscal Year", "Last 365 Days",
]


def _source(*parts: str) -> str:
	return open(frappe.get_app_path("a3_retail", *parts), encoding="utf-8").read()


class TestTheShelves(FrappeTestCase):
	def test_every_shelf_carries_what_mybillbook_carries(self):
		counts = {}
		for spec in book_reports.REPORTS.values():
			counts[spec["section"]] = counts.get(spec["section"], 0) + 1
		self.assertEqual(counts, ON_THE_SHELVES)

	def test_the_shelves_come_first_and_in_its_order(self):
		from a3_retail.api import reports

		keys = [row["key"] for row in reports.catalogue()["categories"]]
		self.assertEqual(keys[:4], ["gst", "transaction", "item", "party"])

	def test_every_report_has_its_three_files(self):
		root = os.path.join(frappe.get_module_path(book_reports.MODULE), "report")
		for name in book_reports.REPORTS:
			slug = frappe.scrub(name)
			for ext in ("py", "js", "json"):
				self.assertTrue(os.path.exists(os.path.join(root, slug, f"{slug}.{ext}")),
				                f"{name}: {ext}")

	def test_every_report_is_installed_and_shelved(self):
		from a3_retail.api import reports

		for name, spec in book_reports.REPORTS.items():
			self.assertTrue(frappe.db.exists("Report", name), name)
			self.assertEqual(reports._category_of(name, book_reports.MODULE), spec["section"])

	def test_the_page_reads_each_report_s_own_filters(self):
		from a3_retail.api import reports

		for name, spec in book_reports.REPORTS.items():
			found = [row["fieldname"] for row in reports.definition(name)["filters"]]
			self.assertEqual(found, [row["fieldname"] for row in spec["filters"]], name)

	def test_a_period_opens_on_this_week(self):
		from frappe.utils import get_first_day_of_week, nowdate

		from a3_retail.api import reports

		rows = {row["fieldname"]: row for row in reports.definition("Purchase Summary")["filters"]}
		self.assertEqual(str(rows["from_date"]["default"]), str(get_first_day_of_week(nowdate())))
		self.assertEqual(str(rows["to_date"]["default"]), nowdate())


class TestTheyRun(FrappeTestCase):
	def test_every_report_answers(self):
		from frappe.desk.query_report import run

		item = frappe.db.get_value("Item", {"is_stock_item": 1}, "name")
		party = frappe.db.get_value("Customer", {}, "name")
		for name, spec in book_reports.REPORTS.items():
			wants = {row["fieldname"] for row in spec["filters"]}
			filters = {"from_date": "2026-04-01", "to_date": frappe.utils.nowdate(),
			           "item_code": item if name == "Stock Detail Report" else None,
			           "party": party if name == "Party Statement (Ledger)" else None}
			filters = {k: v for k, v in filters.items() if v and k in wants}
			out = run(name, filters=filters, ignore_prepared_report=True,
			          are_default_filters=False)
			self.assertTrue(out.get("columns"), name)

	def test_the_two_that_need_choosing_say_so(self):
		for name in ("Stock Detail Report", "Party Statement (Ledger)"):
			self.assertRaises(frappe.ValidationError, book_reports.execute_for, name, {})

	def test_the_balance_sheet_balances(self):
		_columns, rows = book_reports.execute_for("Balance Sheet Summary", {})
		totals = {row["side"]: row["amount"] for row in rows if row.get("bold")}
		self.assertAlmostEqual(totals["Liabilities"], totals["Assets"], places=2)


class TestTheDates(FrappeTestCase):
	def test_the_calendar_offers_mybillbook_s_spans_in_its_order(self):
		script = _source("public", "js", "a3_branch.js")
		at = [script.index(f'["{label}"') for label in DATE_SPANS]
		self.assertEqual(at, sorted(at))

	def test_the_fiscal_year_runs_april_to_march(self):
		script = _source("public", "js", "a3_branch.js")
		self.assertIn("new Date(fiscal, 3, 1), new Date(fiscal + 1, 2, 31)", script)


class TestTheOwnersDashboard(FrappeTestCase):
	def test_head_office_gets_the_overview(self):
		from a3_retail.api import dashboard

		data = dashboard.business_overview()
		for key in ("to_collect", "to_pay", "cash_and_bank", "stock_value",
		            "week_sales", "branch", "latest", "sales"):
			self.assertIn(key, data)
		self.assertEqual(len(data["sales"]["points"]), 7)
		self.assertLessEqual(len(data["latest"]), 5)

	def test_the_chart_can_be_asked_for_by_week(self):
		from a3_retail.api import dashboard

		self.assertEqual(len(dashboard.sales_series("Weekly")["points"]), 8)

	def test_the_figures_are_the_reports_own(self):
		"""The card and the report behind it are one branch's, and the same
		branch's — the overview is read at a counter, not across the chain."""
		from a3_retail.api import dashboard

		data = dashboard.business_overview()
		cards = {card["label"]: card["value"] for card in
		         book_reports.execute_for("Party Wise Outstanding",
		                                  {"branch": data["branch"]})[4]}
		self.assertAlmostEqual(data["to_collect"], cards["To Collect"], places=2)
		self.assertAlmostEqual(data["to_pay"], cards["To Pay"], places=2)

	def test_each_branch_is_counted_on_its_own(self):
		"""Nothing on the screen may quietly add the other six branches in:
		every figure comes from the branch in the topbar."""
		from a3_retail.api import dashboard

		branches = frappe.get_all("Branch", pluck="name", limit=2)
		if len(branches) < 2:
			self.skipTest("one branch on this site")
		first = dashboard.business_overview(branch=branches[0])
		second = dashboard.business_overview(branch=branches[1])
		self.assertEqual(first["branch"], branches[0])
		self.assertEqual(second["branch"], branches[1])
		whole = flt(frappe.db.sql(
			"select ifnull(sum(stock_value), 0) from `tabBin`")[0][0])
		for data in (first, second):
			self.assertLessEqual(flt(data["stock_value"]), whole + 0.01)

	def test_a_counter_does_not_get_it(self):
		from unittest import mock

		from a3_retail.api import dashboard

		with mock.patch.object(dashboard, "may_see_business_overview", lambda: False):
			self.assertRaises(frappe.PermissionError, dashboard.business_overview)

	def test_the_page_lays_it_out_in_mybillbook_s_order(self):
		markup = _source("www", "retail", "dashboard.html")
		# The six cards in the order the shop reads them on its phone, then
		# the transactions and the chart, as myBillBook had them.
		order = [markup.index(text) for text in (
			"Business Overview", "To Collect", "To Pay", "Stock Value",
			"This week's sale", "Cash &amp; Bank", "Reports",
			"Latest Transactions", "See All Transactions", "Sales Report", "Invoices Made")]
		self.assertEqual(order, sorted(order))


class TestTheThreePages(FrappeTestCase):
	"""The categories, one category and one report are pages of their own."""

	def test_the_front_page_is_the_categories_alone(self):
		markup = _source("www", "retail", "reports.html")
		front = markup[markup.index('id="catalogue"'):markup.index('id="shelf"')]
		self.assertIn('id="cats"', front)
		self.assertNotIn('id="q"', front)
		self.assertNotIn('id="list"', front)

	def test_a_category_has_its_own_page_with_the_search_and_the_reports(self):
		markup = _source("www", "retail", "reports.html")
		page = markup[markup.index('id="shelf"'):markup.index('id="viewer"')]
		for part in ('id="shelf-head"', 'id="q"', 'id="scope"', 'id="list"'):
			self.assertIn(part, page)

	def test_a_category_box_reads_on_one_line_with_a_rule_under_it(self):
		script = _source("public", "js", "a3_reports.js")
		top = script[script.index('<span class="rep-cat-top">'):script.index('<span class="rep-cat-note">')]
		order = [top.index(part) for part in ("ctile-ico", "rep-cat-name", "rep-cat-count")]
		self.assertEqual(order, sorted(order))
		self.assertIn(".rep-cat-top { display: flex;", _source("public", "css", "a3_branch.css"))
		self.assertIn("border-bottom: 1px solid var(--line); }",
		              _source("public", "css", "a3_branch.css").split(".rep-cat-top {")[1][:200])

	def test_the_address_says_which_page_is_showing(self):
		"""So the browser's own Back — the only one a phone has — works."""
		script = _source("public", "js", "a3_reports.js")
		self.assertIn('history.pushState({}, "", "/retail/reports" + query);', script)
		self.assertIn('window.addEventListener("popstate", route);', script)

	def test_there_is_a_way_back_from_each_page(self):
		script = _source("public", "js", "a3_reports.js")
		self.assertIn("All Reports", script)
		self.assertIn('"\\u2190 Back to " + (home ? home.label : "Reports")', script)

	def test_view_report_is_the_blue_button(self):
		self.assertIn('class="btn btn-view btn-sm"', _source("public", "js", "a3_reports.js"))
		self.assertIn(".btn-view { background: #2563eb;", _source("public", "css", "a3_branch.css"))

	def test_each_page_has_its_own_ground(self):
		styles = _source("public", "css", "a3_branch.css")
		for page in ("home", "category"):
			self.assertIn(f'body[data-rep-page="{page}"] .main {{ background:', styles)

	def test_a_phone_gets_one_column_and_its_filters(self):
		styles = _source("public", "css", "a3_branch.css")
		phone = styles[styles.index("/* --- Reports on a phone"):]
		self.assertIn(".rep .filter-row { display: grid; }", phone)
		self.assertIn(".rep-cats, .rep-list, .rep-shelfpage .rep-filter-row { grid-template-columns: 1fr;",
		              phone)
