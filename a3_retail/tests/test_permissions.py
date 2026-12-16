# Copyright (c) 2026, Acube Innovations Pvt Ltd and contributors
# See license.txt
"""Branch data isolation (scope step 3, 13.5)."""

import inspect

import frappe
from frappe.tests.utils import FrappeTestCase

from a3_retail.overrides.employee import clear_branch_permissions, sync_user_permissions
from a3_retail.setup.permissions import PERMISSION_MATRIX
from a3_retail.tests.fixtures import ensure_branch, ensure_company, ensure_employee
from a3_retail.utils.permissions import build_branch_condition, get_permitted_branches

BRANCH_USER = "a3test.branchuser@example.com"


class TestBranchIsolation(FrappeTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		ensure_company()
		cls.kochi = ensure_branch("Kochi", "KCH")
		cls.tvm = ensure_branch("Thiruvananthapuram", "TVM")
		cls.user = cls._make_branch_user()

	@classmethod
	def _make_branch_user(cls):
		if not frappe.db.exists("User", BRANCH_USER):
			user = frappe.new_doc("User")
			user.email = BRANCH_USER
			user.first_name = "Branch"
			user.last_name = "Tester"
			user.send_welcome_email = 0
			user.user_type = "System User"
			user.append("roles", {"role": "Sales Executive"})
			user.flags.ignore_permissions = True
			user.insert(ignore_permissions=True)

		employee = frappe.db.get_value("Employee", {"user_id": BRANCH_USER}, "name")
		if not employee:
			employee = ensure_employee("Branch Tester", "Kochi", "Sales Executive")
			doc = frappe.get_doc("Employee", employee)
			doc.user_id = BRANCH_USER
			doc.create_user_permission = 0
			doc.flags.ignore_permissions = True
			doc.save(ignore_permissions=True)

		sync_user_permissions(BRANCH_USER, "Kochi")
		frappe.db.commit()
		return BRANCH_USER

	def test_user_permission_created_for_branch(self):
		self.assertTrue(
			frappe.db.exists("User Permission", {"user": self.user, "allow": "Branch", "for_value": "Kochi"})
		)

	def test_user_permission_scoped_to_kochi_warehouses_only(self):
		values = frappe.get_all(
			"User Permission",
			filters={"user": self.user, "allow": "Warehouse"},
			pluck="for_value",
			distinct=True,
		)
		self.assertTrue(values, "no warehouse permissions were created")
		shared = self.kochi.transit_warehouse
		for warehouse in values:
			if warehouse == shared:
				# Goods In Transit is company-level by design (scope 6.2) and
				# deliberately carries no branch.
				continue
			self.assertEqual(
				frappe.db.get_value("Warehouse", warehouse, "custom_branch"),
				"Kochi",
				f"{warehouse} is not a Kochi warehouse",
			)
		self.assertNotIn(self.tvm.default_warehouse, values)

	def test_permissions_are_never_apply_to_all_doctypes(self):
		"""Masters (Item, Customer) are shared — a blanket permission would hide them."""
		rows = frappe.get_all(
			"User Permission",
			filters={"user": self.user},
			fields=["allow", "apply_to_all_doctypes", "applicable_for"],
		)
		for row in rows:
			self.assertFalse(row.apply_to_all_doctypes, f"{row.allow} applies to all doctypes")
			self.assertTrue(row.applicable_for, f"{row.allow} has no applicable_for")

	def test_permitted_branches_for_branch_user(self):
		self.assertEqual(get_permitted_branches(self.user), ["Kochi"])

	def test_query_condition_restricts_to_branch(self):
		condition = build_branch_condition("Service Job Card", "branch", self.user)
		self.assertIn("Kochi", condition)
		self.assertIn("`tabService Job Card`.`branch`", condition)

	def test_head_office_roles_are_unrestricted(self):
		self.assertEqual(get_permitted_branches("Administrator"), [])
		self.assertEqual(build_branch_condition("Service Job Card", "branch", "Administrator"), "")

	def test_permissions_resync_on_branch_change(self):
		sync_user_permissions(self.user, "Thiruvananthapuram")
		values = frappe.get_all(
			"User Permission", filters={"user": self.user, "allow": "Branch"}, pluck="for_value"
		)
		self.assertEqual(set(values), {"Thiruvananthapuram"})
		# put it back so the other tests in the class are unaffected
		sync_user_permissions(self.user, "Kochi")

	def test_clear_removes_all_managed_permissions(self):
		clear_branch_permissions(self.user)
		self.assertFalse(frappe.db.exists("User Permission", {"user": self.user, "allow": "Branch"}))
		sync_user_permissions(self.user, "Kochi")


class TestPermissionMatrix(FrappeTestCase):
	def test_strict_user_permissions_enabled(self):
		self.assertEqual(frappe.db.get_single_value("System Settings", "apply_strict_user_permissions"), 1)

	def test_every_matrix_role_exists(self):
		for doctype, roles in PERMISSION_MATRIX.items():
			for role in roles:
				self.assertTrue(frappe.db.exists("Role", role), f"{role} (referenced by {doctype}) is missing")

	def test_branch_manager_can_submit_job_cards(self):
		if not frappe.db.exists("DocType", "Service Job Card"):
			self.skipTest("Service Job Card arrives in step 7")
		perm = frappe.db.get_value(
			"Custom DocPerm",
			{"parent": "Service Job Card", "role": "Branch Manager", "permlevel": 0},
			["read", "submit"],
			as_dict=True,
		)
		self.assertTrue(perm and perm.read and perm.submit)

	def test_technician_cannot_delete_job_cards(self):
		if not frappe.db.exists("DocType", "Service Job Card"):
			self.skipTest("Service Job Card arrives in step 7")
		perm = frappe.db.get_value(
			"Custom DocPerm",
			{"parent": "Service Job Card", "role": "Technician", "permlevel": 0},
			["read", "delete"],
			as_dict=True,
		)
		self.assertTrue(perm and perm.read)
		self.assertFalse(perm.delete)

	def test_cost_fields_are_permlevel_gated_on_item(self):
		rows = frappe.get_all(
			"Custom DocPerm",
			filters={"parent": "Item", "permlevel": 1},
			pluck="role",
		)
		self.assertIn("Branch Manager", rows)
		self.assertNotIn("Sales Executive", rows)

	def test_the_counter_can_move_stock(self):
		"""The shops carry handsets across to each other all day.

		Sales Executive is the counter, and without this a technician could post
		a transfer while the person actually serving the customer could not —
		and found out only after filling the dialog in, because the screen
		offered the button to everyone.
		"""
		self.assertIn("C", PERMISSION_MATRIX["Stock Entry"]["Sales Executive"])
		self.assertIn("S", PERMISSION_MATRIX["Stock Entry"]["Sales Executive"])

	def test_whoever_can_add_an_item_can_add_its_category_and_make(self):
		"""The New Item form takes a typed category and a typed make, and the
		save resolves both. A role with Create on Item but not on these fills
		the whole form in and is refused at the save, with nothing it can do
		about it but ask head office."""
		adders = [role for role, flags in PERMISSION_MATRIX["Item"].items() if "C" in flags]
		for master in ("Item Group", "Brand"):
			for role in adders:
				self.assertIn("C", PERMISSION_MATRIX[master].get(role, ""),
				              f"{role} can add an item but not a {master}")

	def test_the_stock_screen_only_offers_what_the_matrix_allows(self):
		"""Every button on the stock workspace is gated on a capability that
		`bootstrap()` reports, and each of those has to mean a real permission —
		a button that is going to be refused is worse than no button."""
		from a3_retail.api import stock_control

		gated = {
			"request": "Stock Request", "procure": "Material Request",
			"transfer": "Stock Entry", "adjust": "Stock Reconciliation",
			"create_item": "Item",
		}
		source = inspect.getsource(stock_control.bootstrap)
		for capability, doctype in gated.items():
			self.assertIn(f'"{capability}"', source,
			              f"bootstrap() must report {capability}")
			self.assertIn(doctype, PERMISSION_MATRIX,
			              f"{doctype} is gated on but not in the matrix")

		markup = open(frappe.get_app_path(
			"a3_retail", "www", "retail", "stock.html")).read()
		script = open(frappe.get_app_path(
			"a3_retail", "public", "js", "a3_stock.js")).read()
		# every action that posts a document starts hidden and is revealed by
		# the capability check, rather than being shown and then refused
		for action in ("request", "procure", "move", "adjust"):
			self.assertIn(f'data-do="{action}" hidden', markup, action)
		self.assertIn("ALLOWED", script)

	def test_whoever_can_raise_a_sales_invoice_can_list_pos_profiles(self):
		"""ERPNext's `get_pos_profile` lists POS Profiles under the user's own
		permissions while pricing an invoice; without at least select, checkout
		fails with "does not have doctype access" for the counter staff."""
		raisers = [role for role, flags in PERMISSION_MATRIX["Sales Invoice"].items() if "C" in flags]
		for role in raisers:
			perm = frappe.db.get_value(
				"Custom DocPerm",
				{"parent": "POS Profile", "role": role, "permlevel": 0},
				["read", "select"],
				as_dict=True,
			)
			self.assertTrue(perm and (perm.read or perm.select), f"{role} cannot list POS Profiles")

	def test_counter_staff_see_pos_profiles_by_name_only(self):
		perm = frappe.db.get_value(
			"Custom DocPerm",
			{"parent": "POS Profile", "role": "Sales Executive", "permlevel": 0},
			["read", "select"],
			as_dict=True,
		)
		self.assertTrue(perm.select)
		self.assertFalse(perm.read, "the profile's income accounts are not for the shop floor")
