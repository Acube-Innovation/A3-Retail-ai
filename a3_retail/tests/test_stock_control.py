# Copyright (c) 2026, Acube Innovations Pvt Ltd and contributors
# See license.txt
"""Branch Stock Control (`/retail/stock`)."""

import os
from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase
from frappe.utils import flt

from a3_retail.api import stock_control as stock
from a3_retail.tests.fixtures import a_user_without_an_employee, ensure_branch, ensure_stock


def user_for(employee_name: str) -> str | None:
	return frappe.db.get_value("Employee", {"employee_name": employee_name}, "user_id")


class TestStockPage(FrappeTestCase):
	def test_the_page_is_one_standalone_document(self):
		folder = frappe.get_app_path("a3_retail", "www", "retail")
		for name in ("stock.html", "stock.py"):
			self.assertTrue(os.path.exists(os.path.join(folder, name)), name)

		markup = open(os.path.join(folder, "stock.html")).read()
		self.assertIn("<!doctype html>", markup.lower())
		self.assertNotIn("{% extends", markup)
		self.assertIn("/assets/a3_retail/js/a3_stock.js", markup)
		self.assertIn("a3_branch.css?v={{ asset_v }}", markup)

	def test_every_operation_is_on_the_one_screen(self):
		markup = open(
			os.path.join(frappe.get_app_path("a3_retail", "www", "retail"), "stock.html")
		).read()
		for piece in ("Request Stock", "Request Procurement", "Move Stock", "Receive Stock",
		              "Stock Adjustment", "Live Stock", "Stock Alerts", "Recent Activity"):
			self.assertIn(piece, markup, piece)
		for tab in ("overview", "purchases", "requests", "transfers", "receipts", "movements",
		            "adjustments", "reservations", "service", "devices"):
			self.assertIn(f'("{tab}"', markup, tab)

	def test_stock_is_a_live_entry_in_the_sidebar(self):
		sidebar = open(
			os.path.join(frappe.get_app_path("a3_retail", "www", "retail"), "_sidebar.html")
		).read()
		self.assertIn('("stock", "Stock", "/retail/stock"', sidebar)

	def test_the_page_prints_through_the_application(self):
		"""No browser-only print layout for stock documents."""
		body = open(frappe.get_app_path("a3_retail", "public", "js", "a3_stock.js")).read()
		self.assertIn("stock_control.print_url", body)
		self.assertNotIn("window.open(\"\", \"_blank\")", body)


class TestStockAccess(FrappeTestCase):
	def test_a_guest_cannot_read_the_shelf(self):
		frappe.set_user("Guest")
		try:
			self.assertRaises(frappe.PermissionError, stock.live_stock)
		finally:
			frappe.set_user("Administrator")

	def test_a_user_without_an_employee_record_is_refused(self):
		"""Administrator is no longer the way to check this: it may stand in at
		a counter it has picked, so the owner can correct a count. Every other
		account with no employee record behind it is still turned away."""
		frappe.set_user(a_user_without_an_employee())
		self.addCleanup(frappe.set_user, "Administrator")
		self.assertRaises(frappe.PermissionError, stock.bootstrap)


class TestStockReads(FrappeTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		ensure_branch("Kochi", "KCH")
		frappe.db.commit()

	def setUp(self):
		user = user_for("Arun Menon")
		if not user:
			self.skipTest("Arun Menon is not provisioned")
		frappe.set_user(user)

	def tearDown(self):
		frappe.set_user("Administrator")

	def test_the_page_starts_with_the_branch_and_what_it_may_do(self):
		boot = stock.bootstrap()
		self.assertEqual(boot["branch"], "Kochi")
		self.assertTrue(boot["warehouses"])
		for key in ("request", "approve", "transfer", "adjust", "procure"):
			self.assertIn(key, boot["can"], key)

	def test_live_stock_is_this_branch_s_own_shelves(self):
		mine = set(stock.bootstrap()["warehouses"])
		for row in stock.live_stock({}, page_size=50)["rows"]:
			self.assertIn(row["warehouse"], mine, row["item_code"])

	def test_a_row_carries_what_the_table_shows(self):
		rows = stock.live_stock({}, page_size=5)["rows"]
		if not rows:
			self.skipTest("no stock in this branch")
		for key in ("item_code", "item_name", "warehouse", "available", "reserved_qty",
		            "incoming", "reorder_level", "status", "branches", "has_serial",
		            "selling_rate", "purchase_rate", "stock_uom"):
			self.assertIn(key, rows[0], key)

	def test_the_list_quotes_both_prices_and_keeps_the_cost_from_a_counter(self):
		"""What it sells for is everybody's; what it cost is a manager's."""
		rows = stock.live_stock({}, page_size=5)["rows"]
		if not rows:
			self.skipTest("no stock in this branch")
		costs = stock.bootstrap()["can"]["see_costs"]
		for row in rows:
			listed = flt(frappe.db.get_value(
				"Item Price", {"item_code": row["item_code"], "selling": 1},
				"price_list_rate", order_by="modified desc"))
			self.assertAlmostEqual(flt(row["selling_rate"]), listed, places=2,
			                       msg=row["item_code"])
			if costs:
				self.assertIsNotNone(row["purchase_rate"], row["item_code"])
			else:
				self.assertIsNone(row["purchase_rate"], row["item_code"])

	def test_available_is_what_is_on_the_shelf_less_what_is_spoken_for(self):
		for row in stock.live_stock({}, page_size=20)["rows"]:
			self.assertAlmostEqual(
				row["available"], flt(row["actual_qty"]) - flt(row["reserved_qty"]), places=3
			)

	def test_status_follows_the_quantity(self):
		for row in stock.live_stock({}, page_size=50)["rows"]:
			if row["available"] <= 0:
				self.assertIn(row["status"], ("Out of Stock", "Incoming"), row["item_code"])
			elif row["available"] <= max(flt(row["reorder_level"]), stock.LOW_STOCK_FLOOR):
				self.assertEqual(row["status"], "Low Stock", row["item_code"])
			else:
				self.assertEqual(row["status"], "Healthy", row["item_code"])

	def test_the_cards_answer_to_the_same_filters_as_the_table(self):
		cards = stock.kpis({"item_group": "Spare Parts"})
		listed = stock.live_stock({"item_group": "Spare Parts"}, page_size=100)
		self.assertEqual(cards["items"]["value"],
		                 len({row["item_code"] for row in listed["rows"]}))

	def test_the_network_view_covers_every_branch_holding_it(self):
		rows = stock.live_stock({}, page_size=5)["rows"]
		if not rows:
			self.skipTest("no stock in this branch")

		data = stock.network(rows[0]["item_code"])
		self.assertEqual(data["branch"], "Kochi")
		self.assertTrue(data["branches"])
		self.assertTrue(any(branch["is_mine"] for branch in data["branches"]))
		self.assertTrue(data["recommendation"])

	def test_the_imei_tab_lists_every_handset_on_a_shelf(self):
		"""One row per unit the Branches tab counts, wherever it sits — this
		branch's own first."""
		item = frappe.db.sql(
			"""select b.item_code from `tabBin` b join `tabItem` i on i.name = b.item_code
			   where i.has_serial_no = 1 and b.actual_qty > 0 limit 1""", pluck=True)
		if not item:
			self.skipTest("no handset on any shelf")

		data = stock.network_serials(item[0])
		on_shelves = sum(flt(row["available"]) + flt(row["reserved"])
		                 for row in stock.network(item[0])["branches"])
		self.assertEqual(len(data["rows"]), on_shelves)
		self.assertTrue(data["has_serial"])
		for row in data["rows"]:
			self.assertTrue(row["imei"])
			self.assertTrue(row["warehouse"])
		mine = [row["is_mine"] for row in data["rows"]]
		self.assertEqual(mine, sorted(mine, reverse=True))

	def test_the_network_window_offers_an_imei_tab(self):
		markup = open(os.path.join(frappe.get_app_path("a3_retail", "www", "retail"),
		                           "stock.html")).read()
		self.assertIn('id="network-views"', markup)
		self.assertIn('data-view="imei"', markup)
		script = open(frappe.get_app_path("a3_retail", "public", "js", "a3_stock.js")).read()
		self.assertIn("stock_control.network_serials", script)
		# Only for an item tracked by IMEI.
		self.assertIn('$("network-views").hidden = !row.has_serial', script)

	def test_every_tab_answers_with_rows_the_page_can_render(self):
		for name in ("overview", "purchases", "requests", "transfers", "receipts", "movements",
		             "adjustments", "reservations", "service", "devices"):
			data = stock.tab(name)
			self.assertIsInstance(data, dict, name)
			self.assertTrue("rows" in data or "panels" in data, name)

	def test_alerts_and_activity_read_from_the_ledger(self):
		for alert in stock.alerts():
			self.assertTrue(alert["text"])
			self.assertTrue(alert.get("filter") or alert.get("tab"), alert["text"])
		for row in stock.activity(5):
			self.assertTrue(row["reference"])


class TestStockActions(FrappeTestCase):
	"""Every action writes an ERPNext document — that is what is asserted here."""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		ensure_branch("Kochi", "KCH")
		frappe.db.commit()

	def setUp(self):
		user = user_for("Arun Menon")
		if not user:
			self.skipTest("Arun Menon is not provisioned")
		frappe.set_user(user)
		self.branch = "Kochi"

	def tearDown(self):
		frappe.set_user("Administrator")

	def _other_branch(self) -> str | None:
		"""A branch that actually has a shelf to send from."""
		for branch in frappe.get_all("Branch", filters={"name": ["!=", self.branch]}, pluck="name"):
			if frappe.get_all("Warehouse", filters={"custom_branch": branch, "disabled": 0},
			                  limit=1):
				return branch
		return None

	def test_a_request_is_a_stock_request_document(self):
		other = self._other_branch()
		if not other:
			self.skipTest("only one branch")

		result = stock.create_request({
			"source_branch": other, "priority": "Normal", "purpose": "Stock Balancing",
			"items": [{"item_code": "ACC-TGL-A55", "qty": 2}],
		})
		doc = frappe.get_doc("Stock Request", result["request"])
		self.assertEqual(doc.requesting_branch, self.branch)
		self.assertEqual(doc.source_branch, other)
		self.assertEqual(doc.docstatus, 1)
		self.assertEqual(flt(doc.items[0].qty), 2)

	def test_a_branch_with_no_shelf_is_named_rather_than_failing_blank(self):
		empty = next((branch for branch in frappe.get_all(
			"Branch", filters={"name": ["!=", self.branch]}, pluck="name")
			if not frappe.get_all("Warehouse", filters={"custom_branch": branch, "disabled": 0},
			                      limit=1)), None)
		if not empty:
			self.skipTest("every branch has a warehouse")

		with self.assertRaises(frappe.ValidationError) as caught:
			stock.create_request({"source_branch": empty,
			                      "items": [{"item_code": "ACC-TGL-A55", "qty": 1}]})
		self.assertIn(empty, str(caught.exception))

	def test_a_request_with_nothing_in_it_is_refused(self):
		other = self._other_branch()
		if not other:
			self.skipTest("only one branch")
		self.assertRaises(frappe.ValidationError, stock.create_request,
		                  {"source_branch": other, "items": []})

	def test_another_branch_s_request_is_not_this_branch_s_to_handle(self):
		foreign = frappe.db.get_value("Stock Request", {
			"source_branch": ["!=", self.branch], "requesting_branch": ["!=", self.branch],
			"docstatus": 1}, "name")
		if not foreign:
			self.skipTest("no request outside this branch")
		self.assertRaises(frappe.ValidationError, stock.approve_request, foreign)

	def test_a_rejection_needs_a_reason(self):
		pending = frappe.db.get_value("Stock Request", {
			"source_branch": self.branch, "status": "Pending Approval", "docstatus": 1}, "name")
		if not pending:
			self.skipTest("nothing pending on this branch")
		self.assertRaises(frappe.ValidationError, stock.reject_request, pending, "   ")

	def test_an_internal_move_is_a_submitted_stock_entry(self):
		warehouses = stock.bootstrap()["warehouses"]
		if len(warehouses) < 2:
			self.skipTest("this branch has one warehouse")

		source = next((w for w in warehouses if stock._available("ACC-TGL-A55", w) >= 2), None)
		if not source:
			self.skipTest("no warehouse holds enough to move")
		target = next(w for w in warehouses if w != source)

		before = stock._available("ACC-TGL-A55", target)
		result = stock.move_stock({
			"source": source, "target": target, "remarks": "test move",
			"items": [{"item_code": "ACC-TGL-A55", "qty": 1}],
		})

		entry = frappe.get_doc("Stock Entry", result["stock_entry"])
		self.assertEqual(entry.docstatus, 1)
		self.assertEqual(entry.purpose, "Material Transfer")
		self.assertEqual(entry.items[0].s_warehouse, source)
		self.assertEqual(entry.items[0].t_warehouse, target)
		self.assertAlmostEqual(stock._available("ACC-TGL-A55", target), before + 1, places=3)

	def test_moving_more_than_there_is_says_so_plainly(self):
		warehouses = stock.bootstrap()["warehouses"]
		if len(warehouses) < 2:
			self.skipTest("this branch has one warehouse")

		with self.assertRaises(frappe.ValidationError) as caught:
			stock.move_stock({
				"source": warehouses[0], "target": warehouses[1],
				"items": [{"item_code": "ACC-TGL-A55", "qty": 999999}],
			})
		self.assertIn("available", str(caught.exception).lower())

	def test_a_move_outside_this_branch_is_refused(self):
		foreign = frappe.db.get_value("Warehouse", {
			"custom_branch": ["not in", [self.branch, ""]], "disabled": 0}, "name")
		if not foreign:
			self.skipTest("no warehouse outside this branch")

		self.assertRaises(frappe.ValidationError, stock.move_stock, {
			"source": stock.bootstrap()["warehouses"][0], "target": foreign,
			"items": [{"item_code": "ACC-TGL-A55", "qty": 1}],
		})

	def _as_head_office(self):
		"""Adjusting is head office's alone; the demo admin has no branch to act
		in, so the branch manager stands in for it here."""
		patcher = patch.object(stock, "_can_adjust", return_value=True)
		patcher.start()
		self.addCleanup(patcher.stop)

	def test_a_branch_cannot_adjust_its_own_stock(self):
		"""Not a Sales, Accessories, Service or Distribution counter — not even its
		manager, and not when a desk grant hands Sales Executive the permission."""
		self.assertFalse(stock.bootstrap()["can"]["adjust"])
		warehouse = stock.bootstrap()["warehouses"][0]
		self.assertRaises(frappe.PermissionError, stock.adjust_stock, {
			"warehouse": warehouse, "reason": "Counted at close of day",
			"items": [{"item_code": "ACC-TGL-A55", "counted": 1}],
		})

	def test_only_head_office_roles_adjust(self):
		self.assertEqual(stock.ADJUST_ROLES, {"A3 Retail Admin", "System Manager"})

	def test_an_adjustment_needs_a_reason(self):
		self._as_head_office()
		warehouse = stock.bootstrap()["warehouses"][0]
		self.assertRaises(frappe.ValidationError, stock.adjust_stock, {
			"warehouse": warehouse, "reason": "  ",
			"items": [{"item_code": "ACC-TGL-A55", "counted": 1}],
		})

	def test_an_adjustment_that_changes_nothing_says_so(self):
		self._as_head_office()
		warehouse = stock.bootstrap()["warehouses"][0]
		counted = stock._available("ACC-TGL-A55", warehouse)

		with self.assertRaises(frappe.ValidationError) as caught:
			stock.adjust_stock({
				"warehouse": warehouse, "reason": "Counted at close of day",
				"items": [{"item_code": "ACC-TGL-A55", "counted": counted}],
			})
		self.assertIn("nothing to adjust", str(caught.exception).lower())

	def test_an_adjustment_is_a_stock_reconciliation(self):
		self._as_head_office()
		warehouse = stock.bootstrap()["warehouses"][0]
		counted = stock._available("ACC-TGL-A55", warehouse)
		if counted <= 0:
			self.skipTest("nothing on this shelf to count")

		# Put the shelf back exactly as it was found, whatever this test does.
		self.addCleanup(lambda: stock.adjust_stock({
			"warehouse": warehouse, "reason": "Restoring after the test",
			"items": [{"item_code": "ACC-TGL-A55", "counted": counted}],
		}))

		result = stock.adjust_stock({
			"warehouse": warehouse, "reason": "Counted at close of day",
			"items": [{"item_code": "ACC-TGL-A55", "counted": counted + 1}],
		})
		doc = frappe.get_doc("Stock Reconciliation", result["adjustment"])
		self.assertEqual(doc.docstatus, 1)
		self.assertIn("Counted at close", doc.remarks)
		self.assertAlmostEqual(stock._available("ACC-TGL-A55", warehouse), counted + 1, places=3)

	def test_procurement_is_a_material_request(self):
		result = stock.request_procurement({
			"items": [{"item_code": "ACC-TGL-A55", "qty": 5}],
			"reason": "Nothing in the network",
		})
		doc = frappe.get_doc("Material Request", result["material_request"])
		self.assertEqual(doc.material_request_type, "Purchase")
		self.assertEqual(doc.docstatus, 1)
		self.assertEqual(flt(doc.items[0].qty), 5)

	def test_nothing_here_writes_a_quantity_by_hand(self):
		"""Stock moves through documents, never through a field update."""
		body = open(frappe.get_app_path("a3_retail", "api", "stock_control.py")).read()
		for forbidden in ("actual_qty\"", "set_value(\"Bin\"", "projected_qty\"", "stock_value\""):
			self.assertNotIn(f'db_set({forbidden}', body, forbidden)
		self.assertNotIn('frappe.db.set_value("Bin"', body)

	def test_the_print_route_is_the_application_s_own(self):
		url = stock.print_url("Stock Request", "SR-KCH-26-0001")
		self.assertIn("frappe.utils.print_format.download_pdf", url)
		self.assertIn("doctype=Stock+Request", url)


class TestWarrantyReturns(FrappeTestCase):
	"""Faulty goods waiting for the dealer, on a shelf of their own."""

	ITEM = "ACC-TGL-A55"

	def setUp(self):
		user = user_for("Arun Menon")
		if not user:
			self.skipTest("Arun Menon is not provisioned")
		branch = ensure_branch("Kochi", "KCH")
		self.shelf = self._shelf(branch)
		frappe.db.set_value("Branch Profile", {"branch": "Kochi"},
		                    "warranty_returns_warehouse", self.shelf)
		ensure_stock(self.ITEM, self.shelf, qty=2)
		frappe.set_user(user)

	def tearDown(self):
		frappe.set_user("Administrator")

	def _shelf(self, branch) -> str:
		name = "Kochi - Warranty Returns"
		existing = frappe.db.get_value("Warehouse", {"warehouse_name": name})
		if existing:
			return existing
		shelf = frappe.new_doc("Warehouse")
		shelf.warehouse_name = name
		shelf.company = branch.company
		shelf.flags.ignore_permissions = True
		shelf.insert()
		return shelf.name

	def test_the_button_counts_what_is_waiting(self):
		waiting = stock.warranty_returns()
		self.assertEqual(waiting["warehouse"], self.shelf)
		self.assertGreaterEqual(waiting["units"], 2)

	def test_the_warranty_view_is_the_shelf_with_one_quantity(self):
		rows = stock.live_stock({"view": "warranty"}, page_size=100)["rows"]
		self.assertTrue(rows)
		for row in rows:
			self.assertEqual(row["warehouse"], self.shelf)
			self.assertEqual(row["status"], "Warranty Return")
			self.assertEqual(row["warranty_return"], flt(row["actual_qty"]))

	def test_faulty_stock_is_not_stock_for_sale(self):
		for row in stock.live_stock({}, page_size=100)["rows"]:
			self.assertNotEqual(row["warehouse"], self.shelf)
		self.assertEqual(stock.kpis({"view": "warranty"}), stock.kpis({}))
		for row in stock.network(self.ITEM)["branches"]:
			self.assertNotEqual(row["warehouse"], self.shelf)

	def test_the_page_offers_the_button_and_swaps_the_columns(self):
		markup = open(os.path.join(frappe.get_app_path("a3_retail", "www", "retail"),
		                           "stock.html")).read()
		self.assertIn('id="warranty-btn"', markup)
		script = open(frappe.get_app_path("a3_retail", "public", "js", "a3_stock.js")).read()
		self.assertIn("stock_control.warranty_returns", script)
		self.assertIn('<th class="num">Warranty Return</th>', script)


class TestTransferLifecycle(FrappeTestCase):
	"""Approve, dispatch, receive — the two legs ERPNext expects."""

	def setUp(self):
		user = user_for("Arun Menon")
		if not user:
			self.skipTest("Arun Menon is not provisioned")
		frappe.set_user(user)

	def tearDown(self):
		frappe.set_user("Administrator")

	def _incoming_request(self) -> str | None:
		"""A request this branch made, that another branch has approved."""
		return frappe.db.get_value("Stock Request", {
			"requesting_branch": "Kochi", "status": "Approved", "docstatus": 1}, "name")

	def test_a_transfer_cannot_be_received_before_it_is_sent(self):
		waiting = self._incoming_request()
		if not waiting:
			self.skipTest("nothing approved and heading here")
		self.assertRaises(frappe.ValidationError, stock.receive_request, waiting, {})

	def test_receiving_more_than_was_sent_is_refused(self):
		in_transit = frappe.db.get_value("Stock Request", {
			"requesting_branch": "Kochi", "status": "In Transit", "docstatus": 1}, "name")
		if not in_transit:
			self.skipTest("nothing in transit to this branch")

		row = frappe.get_all("Stock Request Item", filters={"parent": in_transit},
		                     fields=["item_code", "qty"], limit=1)[0]
		self.assertRaises(
			frappe.ValidationError, stock.receive_request, in_transit,
			{row.item_code: flt(row.qty) + 5},
		)

	def test_a_short_receipt_has_to_be_explained(self):
		in_transit = frappe.db.get_value("Stock Request", {
			"requesting_branch": "Kochi", "status": "In Transit", "docstatus": 1}, "name")
		if not in_transit:
			self.skipTest("nothing in transit to this branch")

		row = frappe.get_all("Stock Request Item", filters={"parent": in_transit},
		                     fields=["item_code", "qty"], limit=1)[0]
		if flt(row.qty) <= 1:
			self.skipTest("cannot be short of one")

		with self.assertRaises(frappe.ValidationError) as caught:
			stock.receive_request(in_transit, {row.item_code: flt(row.qty) - 1})
		self.assertIn("differs", str(caught.exception).lower())


class TestStockSearch(FrappeTestCase):
	"""The item box on Move stock, which had nothing behind it at all.

	It pointed at a `<datalist>` that was never built, so typing a name listed
	nothing and the counter had to know the item code by heart.
	"""

	def setUp(self):
		user = user_for("Vipin S")
		if not user:
			self.skipTest("Vipin S is not provisioned")
		frappe.set_user(user)

	def tearDown(self):
		frappe.set_user("Administrator")

	def _shelf(self):
		for row in stock.network_warehouses():
			if frappe.db.exists("Bin", {"warehouse": row["warehouse"], "actual_qty": (">", 0)}):
				return row["warehouse"]
		return None

	def test_only_what_that_shelf_holds_is_offered(self):
		"""Offering the whole catalogue is how a line gets picked that then
		fails on submit for want of stock."""
		shelf = self._shelf()
		if not shelf:
			self.skipTest("no warehouse with stock on this site")
		for row in stock.search_stock("ba", shelf, 20) or []:
			self.assertGreater(flt(row["available"]), 0)

	def test_a_name_finds_the_item(self):
		shelf = self._shelf()
		if not shelf:
			self.skipTest("no warehouse with stock on this site")
		item = frappe.db.get_value("Bin", {"warehouse": shelf, "actual_qty": (">", 0)}, "item_code")
		word = str(item).split()[0]
		codes = [r["item_code"] for r in stock.search_stock(word, shelf, 40)]
		self.assertIn(item, codes)

	def test_a_stub_is_not_a_search(self):
		"""One letter would return most of the shelf; the box waits for two."""
		shelf = self._shelf()
		if not shelf:
			self.skipTest("no warehouse with stock on this site")
		self.assertEqual(stock.search_stock("a", shelf), [])

	def test_without_a_warehouse_there_is_nothing_to_search(self):
		self.assertEqual(stock.search_stock("phone", None), [])

	def test_a_warehouse_outside_the_chain_is_refused(self):
		with self.assertRaises(frappe.ValidationError):
			stock.search_stock("phone", "Someone Else Store - XX")
