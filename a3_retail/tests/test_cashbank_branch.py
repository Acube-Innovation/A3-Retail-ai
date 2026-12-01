# Copyright (c) 2026, Acube Innovations Pvt Ltd and contributors
# For license information, please see license.txt
"""Cash and bank, one branch at a time.

The page used to answer only for the branch the person was standing in. An
owner comparing two shops had to sign out of one and into the other. Now
every section on it — the tiles, the accounts, the list — takes a branch.

The thing worth guarding is that widening what can be *read* did not widen
what can be *written*. Banking cash is a movement of real money, and posting
it against a branch somebody is merely looking at would leave a cash
difference at two counters at once.
"""

import frappe
from frappe.tests.utils import FrappeTestCase

from a3_retail.api import cashbank


def _src(*parts: str) -> str:
	return open(frappe.get_app_path("a3_retail", *parts), encoding="utf-8").read()


class TestAnOwnerCanLookAtAnyBranch(FrappeTestCase):
	def setUp(self):
		frappe.set_user("sreejithvenugopalsv@gmail.com")
		self.addCleanup(frappe.set_user, "Administrator")
		self.branches = frappe.get_all("Branch Profile", filters={"is_active": 1},
		                               pluck="branch", order_by="branch")
		if len(self.branches) < 2:
			self.skipTest("only one branch on this site")

	def test_each_branch_answers_for_itself(self):
		for branch in self.branches[:4]:
			self.assertEqual(cashbank.summary(branch=branch)["branch"], branch)
			self.assertEqual(cashbank.transactions(limit=1, branch=branch)["branch"],
			                 branch)

	def test_two_branches_do_not_report_the_same_money(self):
		"""If the branch were being ignored, every one would answer alike."""
		seen = {}
		for branch in self.branches:
			rows = cashbank.transactions(limit=5, branch=branch)["rows"]
			seen[branch] = tuple(r.get("voucher_no") for r in rows)
		distinct = {v for v in seen.values() if v}
		self.assertGreater(len(distinct), 1,
		                   f"every branch returned the same vouchers: {seen}")

	def test_asking_for_nothing_gives_your_own(self):
		own = frappe.db.get_value("Employee",
		                          {"user_id": "sreejithvenugopalsv@gmail.com"}, "branch")
		self.assertEqual(cashbank.summary()["branch"], own)
		self.assertEqual(cashbank.summary(branch="")["branch"], own)

	def test_a_branch_that_is_not_there_is_refused(self):
		with self.assertRaises(frappe.ValidationError):
			cashbank.summary(branch="Nowhere At All")


class TestATillSeesItsOwnDrawerAndNobodyElses(FrappeTestCase):
	def setUp(self):
		self.till = "slp@phonexpert.in"
		if not frappe.db.exists("User", self.till):
			self.skipTest("no till login on this site")
		frappe.set_user(self.till)
		self.addCleanup(frappe.set_user, "Administrator")
		self.mine = frappe.db.get_value("Employee", {"user_id": self.till}, "branch")

	def test_its_own_still_works(self):
		self.assertEqual(cashbank.summary()["branch"], self.mine)

	def test_another_branch_is_refused(self):
		other = frappe.db.get_value("Branch Profile",
		                            {"branch": ("!=", self.mine), "is_active": 1}, "branch")
		for call in (lambda: cashbank.summary(branch=other),
		             lambda: cashbank.transactions(limit=1, branch=other)):
			with self.assertRaises(frappe.PermissionError):
				call()

	def test_it_cannot_reach_another_drawer_by_asking_for_its_own_name_oddly(self):
		"""Whitespace is trimmed, so a padded name is still checked."""
		other = frappe.db.get_value("Branch Profile",
		                            {"branch": ("!=", self.mine), "is_active": 1}, "branch")
		with self.assertRaises(frappe.PermissionError):
			cashbank.summary(branch=f"  {other}  ")


class TestReadingWiderDidNotMakeWritingWider(FrappeTestCase):
	"""The part that would cost real money if it were wrong."""

	def test_banking_cash_takes_no_branch(self):
		import inspect

		self.assertNotIn("branch", inspect.signature(cashbank.deposit).parameters)

	def test_it_still_posts_against_the_person_s_own_branch(self):
		source = _src("api", "cashbank.py")
		block = source[source.index("def deposit(payload)"):]
		block = block[:block.index("\ndef ")]
		self.assertIn("employee.branch", block)
		self.assertNotIn("_looking_at", block,
		                 "deposit must not follow the page's branch filter")

	def test_the_screen_turns_banking_off_when_reading_elsewhere(self):
		js = _src("public", "js", "a3_cashbank.js")
		block = js[js.index("function markWhoseMoney()"):]
		block = block[:block.index("\n\tfunction start")]
		self.assertIn("button.disabled = !mine", block)
		self.assertIn("Switch to it at the top", block)


class TestTheFilterOnTheScreen(FrappeTestCase):
	def setUp(self):
		self.js = _src("public", "js", "a3_cashbank.js")
		self.html = _src("www", "retail", "cashbank.html")

	def test_every_section_gets_the_same_branch(self):
		"""The tiles, the accounts and the list are one answer, not three."""
		block = self.js[self.js.index("async function load()"):]
		block = block[:block.index("\n\tfunction paintTiles")]
		self.assertIn('const branch = $("filter-branch").value || null', block)
		self.assertEqual(block.count("branch"), block.count("branch"))
		self.assertIn('cashbank.summary", { branch }', block)
		self.assertIn("filters: sheet ? sheet.get() : {}, branch", block)

	def test_the_options_come_from_the_same_place_as_the_topbar_picker(self):
		"""Two ideas of who may see what is one too many."""
		self.assertIn("a3_retail.api.staff.session_context", self.js)

	def test_it_is_hidden_when_there_is_nothing_to_choose(self):
		block = self.js[self.js.index("async function fillBranches()"):]
		block = block[:block.index("\n\t/**")]
		self.assertIn("branches.length < 2", block)
		self.assertIn('id="branch-row" hidden', self.html)

	def test_the_page_offers_it_above_everything_it_filters(self):
		self.assertLess(self.html.index('id="filter-branch"'),
		                self.html.index('id="tiles"'))
