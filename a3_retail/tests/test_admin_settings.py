# Copyright (c) 2026, Acube Innovations Pvt Ltd and contributors
# For license information, please see license.txt
"""The owner's half of the settings screen, and the numbering behind it.

Two things here are worth more than the rest. A bill number that repeats
under one GSTIN is the failure this app has already had once, so the counter
is only ever allowed to move forward. And a till that can step into another
till does so without a password, which makes that list a permission — so it
is written in one place, by one role, and checked on the way in rather than
by hiding a panel.
"""

import frappe
from frappe.tests.utils import FrappeTestCase

from a3_retail.api import settings
from a3_retail.utils import mbb_series


def _src(*parts: str) -> str:
	return open(frappe.get_app_path("a3_retail", *parts), encoding="utf-8").read()


def _a_till_user() -> str | None:
	return frappe.db.get_value("Employee",
	                           {"user_id": ("like", "%@phonexpert.in"), "status": "Active"},
	                           "name")


class TestOnePrefixPerKindOfCounter(FrappeTestCase):
	def test_the_prefix_lives_on_the_branch_now(self):
		"""It used to be a dictionary in the source, so a new counter needed a
		deploy before it could have a series at all."""
		self.assertTrue(frappe.get_meta("Branch Profile").has_field("invoice_prefix"))

	def test_what_the_shop_sets_beats_what_shipped(self):
		branch = "PhoneXpert Sales PSLA"
		name = frappe.db.get_value("Branch Profile", {"branch": branch}, "name")
		was = frappe.db.get_value("Branch Profile", name, "invoice_prefix")
		self.addCleanup(frappe.db.set_value, "Branch Profile", name, "invoice_prefix", was)
		self.addCleanup(frappe.clear_cache, doctype="Branch Profile")

		frappe.db.set_value("Branch Profile", name, "invoice_prefix", "ZZ")
		frappe.clear_cache(doctype="Branch Profile")
		doc = frappe._dict(doctype="Sales Invoice", branch=branch, is_return=0)
		self.assertEqual(mbb_series._prefix(doc), "ZZ")

	def test_the_shipped_mapping_is_still_the_fallback(self):
		"""A branch whose field is empty must keep numbering exactly as it did
		yesterday, not fall back to SINV-."""
		self.assertIn("PREFIX_BY_BRANCH.get(branch)", _src("utils", "mbb_series.py"))

	def test_counters_of_a_kind_share_one_running_number(self):
		"""Two tills of the same kind on separate sequences would sooner or
		later issue the same bill number under one GSTIN."""
		by_prefix = {}
		for row in frappe.get_all("Branch Profile",
		                          fields=["branch", "invoice_prefix"]):
			if row.invoice_prefix:
				by_prefix.setdefault(row.invoice_prefix, []).append(row.branch)
		self.assertIn("PT", by_prefix)
		for prefix, branches in by_prefix.items():
			kinds = {b.split()[1] for b in branches}
			self.assertEqual(len(kinds), 1,
			                 f"{prefix} is shared by different kinds of counter: {branches}")

	def test_an_amended_bill_keeps_its_number_on_any_prefix(self):
		"""`SV/SL/26-27/41` has to amend like `PT/…` does, inside the sixteen
		characters GST allows."""
		for prefix in ("PT", "PD", "SV"):
			source = f"{prefix}/SL/{mbb_series.FY}/41"
			doc = frappe._dict(doctype="Sales Invoice", name=None, amended_from=source)
			mbb_series.autoname(doc)
			self.assertEqual(doc.name, f"{prefix}/SL/{mbb_series.FY_SHORT}/41-1")
			self.assertLessEqual(len(doc.name), 16, doc.name)


class TestTheCounterOnlyGoesForward(FrappeTestCase):
	def setUp(self):
		if not (frappe.db.get_value("Branch Profile", {"invoice_prefix": "PT"}, "branch")):
			self.skipTest("no branch on PT")

	def test_setting_it_back_is_refused(self):
		"""Two bills with one number under one GSTIN is the whole reason the
		series arrangement exists."""
		series = f"PT/SL/{mbb_series.FY}/"
		current = frappe.db.sql("select current from tabSeries where name = %s", series)
		if not current:
			self.skipTest("PT has not issued anything yet")
		now = int(current[0][0] or 0)

		with self.assertRaises(frappe.ValidationError):
			settings._raise_counter("PT", max(1, now - 5))

		after = frappe.db.sql("select current from tabSeries where name = %s", series)
		self.assertEqual(int(after[0][0] or 0), now, "the counter moved anyway")

	def test_a_prefix_has_to_look_like_one(self):
		for bad in ("", "p", "toolongone", "P1", "pt/sl"):
			with self.assertRaises(frappe.ValidationError, msg=bad):
				settings.save_numbering("PhoneXpert Sales PSLA", bad)


class TestOnlyTheOwnerReachesTheOtherBranches(FrappeTestCase):
	"""The panel is hidden for everyone else, but hiding is a courtesy."""

	def setUp(self):
		self.till = frappe.db.get_value("Employee", {"user_id": "slp@phonexpert.in"}, "user_id")
		if not self.till:
			self.skipTest("no till login on this site")
		self.addCleanup(frappe.set_user, "Administrator")

	def test_a_till_cannot_read_every_branch(self):
		frappe.set_user(self.till)
		with self.assertRaises(frappe.PermissionError):
			settings.admin_overview()

	def test_a_till_cannot_renumber_a_branch(self):
		frappe.set_user(self.till)
		with self.assertRaises(frappe.PermissionError):
			settings.save_numbering("PhoneXpert Sales PSLA", "ZZ")

	def test_a_till_cannot_widen_its_own_access(self):
		frappe.set_user(self.till)
		with self.assertRaises(frappe.PermissionError):
			settings.save_till_access(_a_till_user(), ["PhoneXpert Sales UK"])

	def test_a_till_is_told_it_is_not_an_admin_rather_than_shown_a_panel(self):
		frappe.set_user(self.till)
		self.assertFalse(settings.may_administer())

	def test_every_writing_endpoint_names_the_guard_where_it_can_be_seen(self):
		"""`setup/audit.py` reads the source of anything that saves past
		permissions and wants the guard in the function it is reading."""
		source = _src("api", "settings.py")
		for fn in ("def save_numbering", "def save_branch", "def save_service_rules",
		           "def save_till_access", "def admin_overview"):
			block = source[source.index(fn):]
			block = block[:block.index("\n@frappe.whitelist()")
			              if "\n@frappe.whitelist()" in block else len(block)]
			self.assertIn('require_role("A3 Retail Admin")', block, fn)


class TestATillCanStepIntoAnother(FrappeTestCase):
	def setUp(self):
		self.employee = frappe.db.get_value("Employee", {"user_id": "slu@phonexpert.in"}, "name")
		if not self.employee:
			self.skipTest("no Sales UK till on this site")
		self.was = frappe.db.get_value("Employee", self.employee, "a3_extra_counters")
		self.addCleanup(frappe.db.set_value, "Employee", self.employee,
		                "a3_extra_counters", self.was)
		self.addCleanup(frappe.set_user, "Administrator")

	def test_the_field_exists_to_hold_the_grant(self):
		self.assertTrue(frappe.get_meta("Employee").has_field("a3_extra_counters"))

	def test_a_granted_till_turns_up_in_the_dropdown(self):
		from a3_retail.api.staff import permitted_branches

		settings.save_till_access(self.employee, ["PhoneXpert Accessories UK"])
		allowed = permitted_branches({"name": self.employee, "branch": "PhoneXpert Sales UK"})
		self.assertIn("PhoneXpert Accessories UK", allowed)
		self.assertIn("PhoneXpert Sales UK", allowed, "it keeps its own till")

	def test_a_name_that_is_not_a_branch_is_dropped_not_stored(self):
		"""A dead option in the dropdown is worse than none."""
		out = settings.save_till_access(self.employee, ["Nowhere At All"])
		self.assertEqual(out["granted"], [])
		self.assertIn("Nowhere At All", out["dropped"])

	def test_its_own_branch_is_not_an_other_till(self):
		out = settings.save_till_access(self.employee, ["PhoneXpert Sales UK"])
		self.assertEqual(out["granted"], [])

	def test_the_list_adds_to_the_same_shop_checkbox_rather_than_replacing_it(self):
		source = _src("api", "staff.py")
		self.assertIn("_counters_at_the_same_site(employee, home) + _granted_counters(employee)",
		              source)

	def test_no_duplicate_when_both_routes_offer_the_same_till(self):
		from a3_retail.api.staff import permitted_branches

		frappe.db.set_value("Employee", self.employee, "a3_can_switch_counter", 1,
		                    update_modified=False)
		self.addCleanup(frappe.db.set_value, "Employee", self.employee,
		                "a3_can_switch_counter", 0)
		settings.save_till_access(self.employee, ["PhoneXpert Accessories UK"], same_site=1)
		allowed = permitted_branches({"name": self.employee, "branch": "PhoneXpert Sales UK"})
		self.assertEqual(len(allowed), len(set(allowed)), allowed)


class TestTheVelleradaTillLogins(FrappeTestCase):
	def test_the_patch_runs_on_a_live_site(self):
		self.assertIn("a3_retail.patches.vellarada_tills_can_sign_in", _src("patches.txt"))

	def test_it_carries_no_password(self):
		"""A patch lives in the repository, and so would the password."""
		source = _src("patches", "vellarada_tills_can_sign_in.py")
		for word in ("new_password", "update_password", "PhoneXpert@"):
			self.assertNotIn(word, source, word)

	def test_each_till_is_a_website_user_not_a_desk_one(self):
		"""Inserting the Employee hands the account Frappe's own Employee
		role, which has desk access and would pull the till into the desk."""
		for login in ("slv@phonexpert.in", "acv@phonexpert.in", "svv@phonexpert.in"):
			if not frappe.db.exists("User", login):
				self.skipTest("the till patch has not run on this site")
			self.assertEqual(frappe.db.get_value("User", login, "user_type"),
			                 "Website User", login)
			roles = {r.role for r in frappe.get_doc("User", login).roles}
			self.assertNotIn("Employee", roles, login)
			self.assertIn("A3 Branch Staff", roles, login)

	def test_each_one_knows_which_counter_it_is(self):
		for code, branch in (("slv", "PhoneXpert Sales VLD"),
		                     ("acv", "PhoneXpert Accessories VLD"),
		                     ("svv", "PhoneXpert Services VLD")):
			row = frappe.db.get_value("Employee", {"user_id": f"{code}@phonexpert.in"},
			                          ["branch", "employee_name"], as_dict=True)
			if not row:
				self.skipTest("the till patch has not run on this site")
			self.assertEqual(row.branch, branch)
			self.assertEqual(row.employee_name, f"{code.upper()} Counter")
