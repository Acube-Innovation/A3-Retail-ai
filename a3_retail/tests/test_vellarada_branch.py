# Copyright (c) 2026, Acube Innovations Pvt Ltd and contributors
# For license information, please see license.txt
"""The third shop: Vellarada, three tills, no stock.

The patch copies each till from its opposite number at Udayankulangara, so
most of what is worth testing is that the copy is faithful and that the few
things which must be Vellarada's own really are — a till pointing at another
shop's warehouse or cost centre would put its stock and its profit on the
wrong shop, and nothing on screen would say so.
"""

import frappe
from frappe.tests.utils import FrappeTestCase

from a3_retail.patches.vellarada_branch_opens import SITE, TILLS


def _src(*parts: str) -> str:
	return open(frappe.get_app_path("a3_retail", *parts), encoding="utf-8").read()


class TestTheShopIsOpen(FrappeTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.profiles = {
			row.branch: row for row in frappe.get_all(
				"Branch Profile", filters={"site": SITE},
				fields=["name", "branch", "branch_code", "branch_type", "company",
				        "cost_center", "sales_cost_center", "service_cost_center",
				        "default_warehouse", "service_warehouse", "address",
				        "gstin", "state_code", "branch_manager", "is_active",
				        "is_head_office"])
		}
		if not cls.profiles:
			raise cls.skipTest(cls, "the Vellarada patch has not run on this site")

	def test_all_three_tills_are_there(self):
		self.assertEqual(sorted(self.profiles), sorted(spec["branch"] for spec in TILLS))

	def test_each_is_a_branch_in_its_own_right(self):
		for branch in self.profiles:
			self.assertTrue(frappe.db.exists("Branch", branch), branch)

	def test_the_counters_are_what_they_say_they_are(self):
		self.assertEqual(self.profiles["PhoneXpert Sales VLD"].branch_type, "Sales Only")
		self.assertEqual(self.profiles["PhoneXpert Accessories VLD"].branch_type, "Sales Only")
		self.assertEqual(self.profiles["PhoneXpert Services VLD"].branch_type, "Service Only")

	def test_the_codes_follow_the_shop_s_convention(self):
		"""SL/AC/SV for the counter, a letter for the site."""
		self.assertEqual(
			{p.branch: p.branch_code for p in self.profiles.values()},
			{"PhoneXpert Sales VLD": "SLV",
			 "PhoneXpert Accessories VLD": "ACV",
			 "PhoneXpert Services VLD": "SVV"})

	def test_no_code_collides_with_a_till_that_already_existed(self):
		codes = frappe.get_all("Branch Profile", fields=["branch_code"], pluck="branch_code")
		self.assertEqual(len(codes), len(set(codes)), f"duplicate branch code in {codes}")

	def test_none_of_them_claims_to_be_head_office(self):
		for branch, row in self.profiles.items():
			self.assertFalse(row.is_head_office, branch)

	def test_all_three_are_open_for_business(self):
		for branch, row in self.profiles.items():
			self.assertTrue(row.is_active, branch)


class TestItKeepsItsOwnNumbers(FrappeTestCase):
	"""A till on another shop's shelf or cost centre is the failure that
	shows up a quarter later, in somebody else's profit."""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.rows = frappe.get_all(
			"Branch Profile", filters={"site": SITE},
			fields=["branch", "cost_center", "sales_cost_center", "service_cost_center",
			        "default_warehouse", "service_warehouse", "damaged_warehouse"])
		if not cls.rows:
			raise cls.skipTest(cls, "the Vellarada patch has not run on this site")

	def test_every_warehouse_belongs_to_the_till_that_uses_it(self):
		for row in self.rows:
			for field in ("default_warehouse", "service_warehouse", "damaged_warehouse"):
				value = row.get(field)
				if value:
					self.assertTrue(value.startswith(row.branch),
					                f"{row.branch}.{field} points at {value}")

	def test_every_cost_centre_belongs_to_the_till_that_uses_it(self):
		for row in self.rows:
			for field in ("cost_center", "sales_cost_center", "service_cost_center"):
				value = row.get(field)
				if value:
					self.assertTrue(value.startswith(row.branch),
					                f"{row.branch}.{field} points at {value}")

	def test_no_two_tills_share_a_shelf(self):
		shelves = [row.default_warehouse for row in self.rows if row.default_warehouse]
		self.assertEqual(len(shelves), len(set(shelves)))


class TestItOpensEmpty(FrappeTestCase):
	"""The shop moves or receives its own stock. An opening balance invented
	by a patch would be wrong the moment it was written."""

	def setUp(self):
		self.warehouses = frappe.get_all(
			"Warehouse", filters={"name": ("like", f"%{SITE}%")}, pluck="name")
		if not self.warehouses:
			self.skipTest("the Vellarada patch has not run on this site")

	def test_the_shelves_exist(self):
		self.assertEqual(len(self.warehouses), len(TILLS))

	def test_and_nothing_is_on_them(self):
		for warehouse in self.warehouses:
			self.assertEqual(frappe.db.count("Stock Ledger Entry", {"warehouse": warehouse}), 0,
			                 f"{warehouse} already has stock movement")
			self.assertEqual(frappe.db.count("Bin", {"warehouse": warehouse}), 0, warehouse)

	def test_the_patch_posts_no_stock_at_all(self):
		"""Nothing in it reaches for a document that could move stock."""
		source = _src("patches", "vellarada_branch_opens.py")
		for forbidden in ("Stock Entry", "Stock Reconciliation", "Purchase Receipt",
		                  "opening_stock", "Bin"):
			self.assertNotIn(forbidden, source, forbidden)


class TestTheAddress(FrappeTestCase):
	def setUp(self):
		self.name = frappe.db.get_value("Address",
		                                {"address_title": "PhoneXpert Vellarada"}, "name")
		if not self.name:
			self.skipTest("the Vellarada patch has not run on this site")

	def test_it_is_the_one_the_shop_gave(self):
		doc = frappe.get_doc("Address", self.name)
		self.assertIn("KSRTC", doc.address_line1)
		self.assertIn("Vellarada", f"{doc.address_line1} {doc.address_line2}")
		self.assertEqual(doc.city, "Thiruvananthapuram")
		self.assertEqual(doc.state, "Kerala")
		self.assertEqual(doc.pincode, "695505")

	def test_all_three_tills_bill_from_it(self):
		rows = frappe.get_all("Branch Profile", filters={"site": SITE}, pluck="address")
		self.assertEqual(set(rows), {self.name})

	def test_it_carries_the_state_india_compliance_reads(self):
		doc = frappe.get_doc("Address", self.name)
		if doc.meta.has_field("gst_state_number"):
			self.assertEqual(doc.gst_state_number, "32", "Kerala")


class TestThePatchItself(FrappeTestCase):
	def setUp(self):
		self.source = _src("patches", "vellarada_branch_opens.py")

	def test_it_runs_on_a_live_site(self):
		self.assertIn("a3_retail.patches.vellarada_branch_opens", _src("patches.txt"))

	def test_running_it_again_opens_nothing(self):
		from a3_retail.patches.vellarada_branch_opens import execute

		before = (frappe.db.count("Branch"), frappe.db.count("Branch Profile"),
		          frappe.db.count("Warehouse"), frappe.db.count("Cost Center"))
		execute()
		after = (frappe.db.count("Branch"), frappe.db.count("Branch Profile"),
		         frappe.db.count("Warehouse"), frappe.db.count("Cost Center"))
		self.assertEqual(before, after)

	def test_it_copies_rather_than_retypes(self):
		"""Forty settings typed out again is how two shops end up quietly
		different."""
		self.assertIn("COPIED", self.source)
		for spec in TILLS:
			self.assertIn(spec["like"], self.source)

	def test_it_refuses_to_half_make_a_till(self):
		"""If the till it copies is not there, nothing is created for it."""
		self.assertIn('if not frappe.db.exists("Branch Profile", {"branch": spec["like"]})',
		              self.source)

	def test_the_review_link_is_left_blank_on_purpose(self):
		"""Vellarada is its own Google listing. Copying another shop's would
		send its customers to the wrong reviews; blank drops the button."""
		self.assertNotIn("google_review_code", self.source.split('"""', 2)[2])
		for row in frappe.get_all("Branch Profile", filters={"site": SITE},
		                          fields=["branch", "google_review_code"]):
			self.assertFalse((row.google_review_code or "").strip(), row.branch)
