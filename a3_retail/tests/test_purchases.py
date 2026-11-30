# Copyright (c) 2026, Acube Innovations Pvt Ltd and contributors
# See license.txt
"""Branch purchase entry (`/retail/purchases`) — the supplier bill that brings
stock in."""

import os

import frappe
from frappe.tests.utils import FrappeTestCase
from frappe.utils import flt

from a3_retail.api import purchases
from a3_retail.tests.fixtures import ensure_branch, ensure_stock


def user_for(employee_name: str) -> str | None:
	return frappe.db.get_value("Employee", {"employee_name": employee_name}, "user_id")


class TestPurchasesPage(FrappeTestCase):
	def test_the_page_is_a_standalone_document(self):
		folder = frappe.get_app_path("a3_retail", "www", "retail")
		for name in ("purchases.html", "purchases.py"):
			self.assertTrue(os.path.exists(os.path.join(folder, name)), name)

		markup = open(os.path.join(folder, "purchases.html")).read()
		self.assertIn("<!doctype html>", markup.lower())
		self.assertNotIn("{% extends", markup)
		self.assertIn("/assets/a3_retail/js/a3_purchases.js", markup)

	def test_recording_one_is_a_screen_of_its_own(self):
		folder = frappe.get_app_path("a3_retail", "www", "retail")
		for name in ("purchase_entry.html", "purchase_entry.py"):
			self.assertTrue(os.path.exists(os.path.join(folder, name)), name)

		entry = open(os.path.join(folder, "purchase_entry.html")).read()
		self.assertIn("/assets/a3_retail/js/a3_purchase_entry.js", entry)
		# the supplier and the item are both addable without leaving the page
		self.assertIn('id="supplier-new"', entry)
		self.assertIn('id="ni-modal"', entry)
		self.assertIn('id="s-gstin"', entry)

		# and the list hands off to it rather than opening a dialog
		listing = open(os.path.join(folder, "purchases.html")).read()
		self.assertIn("/retail/purchase_entry", listing)
		self.assertNotIn('id="purchase-modal"', listing)

	def test_the_three_dialogs_a_line_needs(self):
		"""Items, their IMEIs and an item nobody has catalogued yet.

		A rep reads out a dozen lines in a row, so each of these is gathered in
		one place and closed again rather than pushed into the bill itself.
		"""
		entry = open(frappe.get_app_path(
			"a3_retail", "www", "retail", "purchase_entry.html")).read()

		# picking items: both prices and the shelf count, side by side
		self.assertIn('id="pick-modal"', entry)
		for column in ("Item Name", "Item Code", "Stock", "Sales Price",
		               "Purchase Price", "Quantity"):
			self.assertIn(column, entry)
		self.assertIn('id="pick-gun"', entry)

		# the handsets, one row each rather than a paragraph of numbers
		self.assertIn('id="imei-modal"', entry)
		self.assertIn("IMEI/Serial No", entry)
		self.assertIn('id="imei-rows"', entry)

		# a new item, with the figures the shop actually quotes
		self.assertIn('data-pane="basic"', entry)
		self.assertIn('data-pane="stock"', entry)
		self.assertIn('data-pane="pricing"', entry)
		for field in ("ni-name", "ni-cost", "ni-price", "ni-gst", "ni-code",
		              "ni-hsn", "ni-serial"):
			self.assertIn(f'id="{field}"', entry)

	def test_the_bill_prints_in_the_shape_the_shop_files(self):
		"""The distributor's bill, rendered without ever reaching the database.

		`frappe.get_print` takes the document object, so the whole sheet can be
		exercised against a bill built in memory — which matters here, because
		`get_print` commits and a rollback would not take a real one back.
		"""
		if not frappe.db.exists("Print Format", "A3 Purchase Invoice"):
			self.skipTest("print formats have not been installed on this site")

		supplier = frappe.db.get_value("Supplier", {"disabled": 0}, "name")
		if not supplier:
			self.skipTest("needs a supplier")

		doc = frappe.new_doc("Purchase Invoice")
		doc.name = "_T-PINV-PRINT"
		doc.company = frappe.db.get_single_value("Global Defaults", "default_company")
		doc.supplier = supplier
		doc.supplier_name = "A3 Probe Distributors"
		doc.posting_date = "2026-10-10"
		doc.bill_no = "APL2627E01034"
		doc.currency = "INR"
		doc.conversion_rate = 1
		row = doc.append("items", {})
		row.item_code = row.item_name = "A3 Probe Handset"
		row.gst_hsn_code = "85171300"
		row.qty = 2
		row.uom = row.stock_uom = "PCS"
		row.rate = row.net_rate = 10000
		row.amount = row.net_amount = row.base_net_amount = 20000
		row.use_serial_batch_fields = 1
		row.serial_no = "860123456789011\n860123456789029"
		doc.total_qty = 2
		doc.total = doc.net_total = doc.base_net_total = 20000
		for head in ("Input Tax CGST - PT", "Input Tax SGST - PT"):
			tax = doc.append("taxes", {})
			tax.charge_type = "On Net Total"
			tax.account_head = head
			tax.description = head
			tax.rate = 9
			tax.tax_amount = tax.base_tax_amount_after_discount_amount = 1800
		doc.total_taxes_and_charges = 3600
		doc.grand_total = doc.rounded_total = 23600
		doc.outstanding_amount = 23600

		html = frappe.get_print("Purchase Invoice", doc.name,
		                        print_format="A3 Purchase Invoice", doc=doc)

		self.assertFalse(frappe.db.exists("Purchase Invoice", doc.name),
		                 "rendering must not put a bill on the ledger")

		# it says what kind of document it is, and whose numbers are on it
		self.assertIn("PURCHASE", html)
		self.assertIn("BILL FROM", html)
		self.assertIn("SHIP FROM", html)
		self.assertIn("A3 Probe Distributors", html)
		# the supplier's own number, which is what their ledger calls this
		self.assertIn("Original Invoice No.", html)
		self.assertIn("APL2627E01034", html)
		# the handsets, under the line they arrived on
		self.assertIn("860123456789011", html)
		self.assertIn("860123456789029", html)
		self.assertIn("85171300", html)
		# the input credit this bill carries
		self.assertIn("HSN/SAC", html)
		self.assertIn("CGST", html)
		self.assertIn("Total Amount (in words)", html)
		# and what is still owed on it
		self.assertIn("PAID AMOUNT", html)
		self.assertIn("BALANCE AMOUNT", html)

	def test_a_settled_bill_does_not_print_a_balance(self):
		"""A bill with nothing owing is filed, not chased — a bold zero reads
		like a demand."""
		if not frappe.db.exists("Print Format", "A3 Purchase Invoice"):
			self.skipTest("print formats have not been installed on this site")
		supplier = frappe.db.get_value("Supplier", {"disabled": 0}, "name")
		if not supplier:
			self.skipTest("needs a supplier")

		doc = frappe.new_doc("Purchase Invoice")
		doc.name = "_T-PINV-PAID"
		doc.company = frappe.db.get_single_value("Global Defaults", "default_company")
		doc.supplier = supplier
		doc.supplier_name = "A3 Probe Distributors"
		doc.posting_date = "2026-10-10"
		doc.currency = "INR"
		doc.conversion_rate = 1
		row = doc.append("items", {})
		row.item_code = row.item_name = "A3 Probe Handset"
		row.qty = 1
		row.uom = row.stock_uom = "PCS"
		row.rate = row.net_rate = 1000
		row.amount = row.net_amount = row.base_net_amount = 1000
		doc.total_qty = 1
		doc.total = doc.net_total = doc.base_net_total = 1000
		doc.grand_total = doc.rounded_total = 1000
		doc.outstanding_amount = 0

		html = frappe.get_print("Purchase Invoice", doc.name,
		                        print_format="A3 Purchase Invoice", doc=doc)
		self.assertIn("PAID AMOUNT", html)
		self.assertNotIn("BALANCE AMOUNT", html)

	def test_the_menu_offers_it(self):
		sidebar = open(frappe.get_app_path(
			"a3_retail", "www", "retail", "_sidebar.html")).read()
		self.assertIn("/retail/purchases", sidebar)


class TestWhatTheSupplierIsOwed(FrappeTestCase):
	"""A purchase rate is quoted before tax.

	The rep's invoice reads 81,271.19 a handset and 95,900 to pay. A bill
	entered without GST understates what the supplier is owed, and claims no
	input credit at all.
	"""

	def test_the_bill_carries_gst(self):
		"""Taxed in the builder both doors go through — Save and Hold alike."""
		import inspect

		source = inspect.getsource(purchases._build)
		self.assertIn("_apply_tax(doc, employee)", source,
		              "a purchase has to be taxed before it posts")
		self.assertIn("_build(data, employee", inspect.getsource(purchases.create))

	def test_the_rate_comes_off_the_items(self):
		import inspect

		from a3_retail.utils import tax

		source = inspect.getsource(tax.bill_rate)
		self.assertIn("item_rate", source)
		# a mixed bill takes the highest rate its lines carry
		self.assertIn("max(rates)", source)

	def test_an_unregistered_supplier_charges_nothing(self):
		"""A dealer with no GSTIN cannot charge it, and india_compliance refuses
		the document outright if the bill tries to.

		Asked of the function rather than of its source: the line this used to
		read for has a second clause on it now, because reverse charge is the
		one case where a supplier with no GSTIN still produces a tax template.
		"""
		from a3_retail.api.purchases import _company
		from a3_retail.utils import tax

		company = _company()
		branch = frappe.db.get_value("Branch Profile",
		                             {"is_active": 1, "company": company}, "branch")
		unregistered = next(
			(row.name for row in frappe.get_all("Supplier", fields=["name"],
			                                    filters={"disabled": 0}, limit=300)
			 if not tax.supplier_gstin(row.name)), None)
		if not unregistered:
			self.skipTest("every supplier on this site has a GSTIN")

		self.assertIsNone(
			tax.input_gst_template(company, branch, unregistered, 18),
			"a plain bill from an unregistered dealer must carry no GST")

	def test_reverse_charge_is_the_exception_to_that(self):
		"""Reverse charge exists for exactly this supplier: they charge nothing
		because they cannot, and the shop owes the tax itself. Refusing for want
		of a GSTIN would refuse the case the feature is for."""
		from a3_retail.api.purchases import _company
		from a3_retail.utils import tax

		company = _company()
		branch = frappe.db.get_value("Branch Profile",
		                             {"is_active": 1, "company": company}, "branch")
		unregistered = next(
			(row.name for row in frappe.get_all("Supplier", fields=["name"],
			                                    filters={"disabled": 0}, limit=300)
			 if not tax.supplier_gstin(row.name)), None)
		if not unregistered:
			self.skipTest("every supplier on this site has a GSTIN")

		template = tax.input_gst_template(company, branch, unregistered, 18,
		                                  reverse_charge=True)
		self.assertTrue(template)
		self.assertIn("RCM", template)

	def test_in_state_splits_and_out_of_state_does_not(self):
		"""Buying inside Kerala is CGST and SGST; from outside it is one IGST
		line. Which it is comes off the supplier's own GSTIN."""
		import inspect

		from a3_retail.utils import tax

		source = inspect.getsource(tax.input_gst_template)
		self.assertIn("Out-state", source)
		self.assertIn("In-state", source)
		self.assertIn("startswith(str(ours))", source)

	def test_the_templates_it_asks_for_exist(self):
		company = frappe.db.get_single_value("Global Defaults", "default_company")
		if not company:
			self.skipTest("no company on this site")
		for rate in (5, 12, 18, 28):
			for kind in ("In-state", "Out-state"):
				title = f"Input GST {kind} {rate}%"
				self.assertTrue(
					frappe.db.exists("Purchase Taxes and Charges Template",
					                 {"title": title, "company": company}),
					f"{title} is missing — a purchase at {rate}% could not be taxed")

	def test_the_counter_is_shown_the_tax_before_it_saves(self):
		"""The rep reads a total off their own bill; the screen has to agree with
		it before anybody presses save."""
		markup = open(frappe.get_app_path(
			"a3_retail", "www", "retail", "purchase_entry.html")).read()
		for field in ("p-taxable", "p-gst-rate", "p-gst", "p-total"):
			self.assertIn(f'id="{field}"', markup, field)


class TestBranchPurchases(FrappeTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		profile = ensure_branch("Kochi", "KCH")
		cls.branch = "Kochi"
		cls.warehouse = profile.default_warehouse
		ensure_stock("ACC-TGL-A55", cls.warehouse, qty=5, rate=200)
		frappe.db.commit()

	def setUp(self):
		user = user_for("Kochi Manager")
		if not user:
			self.skipTest("Kochi Manager is not provisioned")
		frappe.set_user(user)

	def tearDown(self):
		frappe.set_user("Administrator")

	def _supplier(self) -> str:
		return purchases.create_supplier("Kochi Distributors", "9400000001")["name"]

	def _qty(self) -> float:
		return flt(frappe.db.get_value(
			"Bin", {"item_code": "ACC-TGL-A55", "warehouse": self.warehouse}, "actual_qty"))

	def test_a_purchase_brings_the_goods_into_the_branch_store(self):
		before = self._qty()
		result = purchases.create({
			"supplier": self._supplier(),
			"bill_no": "KD/2026/41",
			"items": [{"item_code": "ACC-TGL-A55", "qty": 10, "rate": 150}],
		})

		invoice = frappe.get_doc("Purchase Invoice", result["purchase"])
		self.assertEqual(invoice.docstatus, 1)
		self.assertEqual(invoice.update_stock, 1)
		self.assertEqual(self._qty(), before + 10)

	def test_an_unpaid_bill_stays_on_the_suppliers_account(self):
		result = purchases.create({
			"supplier": self._supplier(),
			"items": [{"item_code": "ACC-TGL-A55", "qty": 2, "rate": 150}],
		})
		self.assertGreater(result["outstanding"], 0)

	def test_paying_the_rep_settles_the_bill(self):
		result = purchases.create({
			"supplier": self._supplier(),
			"items": [{"item_code": "ACC-TGL-A55", "qty": 2, "rate": 150}],
			"paid_amount": 300,
			"mode_of_payment": "Cash",
		})
		self.assertEqual(
			flt(frappe.db.get_value("Purchase Invoice", result["purchase"], "outstanding_amount")),
			0,
		)

	def _two_modes(self):
		"""Two ways of paying that both have an account behind them."""
		company = frappe.db.get_single_value("Global Defaults", "default_company")
		modes = frappe.get_all(
			"Mode of Payment Account",
			filters={"company": company, "default_account": ["is", "set"],
			         "parent": ["in", frappe.get_all(
			             "Mode of Payment", filters={"enabled": 1}, pluck="name")]},
			pluck="parent", order_by="parent")
		modes = list(dict.fromkeys(modes))
		if len(modes) < 2:
			self.skipTest("fewer than two payment modes have an account")
		return modes[0], modes[1]

	def test_a_bill_can_be_paid_in_two_forms(self):
		first, second = self._two_modes()
		result = purchases.create({
			"supplier": self._supplier(),
			"items": [{"item_code": "ACC-TGL-A55", "qty": 2, "rate": 150}],
			"payments": [{"mode_of_payment": first, "amount": 100},
			             {"mode_of_payment": second, "amount": 200}],
		})
		paid = frappe.get_all(
			"Payment Entry Reference",
			filters={"reference_name": result["purchase"], "docstatus": 1},
			fields=["parent", "allocated_amount"])
		modes = {frappe.db.get_value("Payment Entry", row.parent, "mode_of_payment"):
		         flt(row.allocated_amount) for row in paid}
		self.assertEqual(modes, {first: 100.0, second: 200.0})
		self.assertEqual(flt(result["outstanding"]), 0)

	def test_a_split_may_leave_the_rest_on_the_suppliers_account(self):
		first, second = self._two_modes()
		result = purchases.create({
			"supplier": self._supplier(),
			"items": [{"item_code": "ACC-TGL-A55", "qty": 2, "rate": 150}],
			"payments": [{"mode_of_payment": first, "amount": 50},
			             {"mode_of_payment": second, "amount": 100}],
		})
		self.assertAlmostEqual(flt(result["outstanding"]),
		                       flt(result["grand_total"]) - 150, places=2)

	def test_a_split_that_comes_to_more_than_the_bill_is_refused(self):
		first, second = self._two_modes()
		with self.assertRaises(frappe.ValidationError):
			purchases.create({
				"supplier": self._supplier(),
				"items": [{"item_code": "ACC-TGL-A55", "qty": 1, "rate": 150}],
				"payments": [{"mode_of_payment": first, "amount": 150},
				             {"mode_of_payment": second, "amount": 150}],
			})

	def test_two_lines_in_the_same_form_are_one_payment(self):
		rows = purchases._payment_rows({"payments": [
			{"mode_of_payment": "Cash", "amount": 100},
			{"mode_of_payment": "Cash", "amount": 50},
			{"mode_of_payment": "Cash", "amount": 0}]})
		self.assertEqual(rows, [{"mode_of_payment": "Cash", "amount": 150.0}])

	def test_a_payment_in_a_form_the_shop_does_not_use_is_refused(self):
		self.assertRaises(frappe.ValidationError, purchases._payment_rows,
		                  {"payments": [{"mode_of_payment": "Seashells", "amount": 10}]})

	def test_the_screen_offers_the_split(self):
		folder = frappe.get_app_path("a3_retail")
		markup = open(os.path.join(folder, "www", "retail", "purchase_entry.html")).read()
		script = open(os.path.join(folder, "public", "js", "a3_purchase_entry.js")).read()
		self.assertIn('id="p-split-toggle"', markup)
		self.assertIn("function setSplit(on)", script)
		self.assertIn("payments: state.split", script)

	def test_paying_more_than_the_bill_is_refused(self):
		with self.assertRaises(frappe.ValidationError):
			purchases.create({
				"supplier": self._supplier(),
				"items": [{"item_code": "ACC-TGL-A55", "qty": 1, "rate": 150}],
				"paid_amount": 5000,
				"mode_of_payment": "Cash",
			})

	def test_a_purchase_with_no_lines_is_refused(self):
		with self.assertRaises(frappe.ValidationError):
			purchases.create({"supplier": self._supplier(), "items": []})

	def test_a_purchase_without_a_supplier_is_refused(self):
		with self.assertRaises(frappe.ValidationError):
			purchases.create({"items": [{"item_code": "ACC-TGL-A55", "qty": 1, "rate": 150}]})

	def test_a_future_dated_purchase_is_refused(self):
		with self.assertRaises(frappe.ValidationError):
			purchases.create({
				"supplier": self._supplier(),
				"date": frappe.utils.add_days(frappe.utils.nowdate(), 3),
				"items": [{"item_code": "ACC-TGL-A55", "qty": 1, "rate": 150}],
			})

	def test_a_gstin_gives_up_its_state_without_the_api(self):
		"""The first two digits are the state code, so that much always works."""
		info = purchases.gstin_info("32BOTPV1014F1Z0")
		self.assertEqual(info["gstin"], "32BOTPV1014F1Z0")
		self.assertEqual(info["state"], "Kerala")

	def test_a_mistyped_gstin_is_refused(self):
		with self.assertRaises(Exception):
			purchases.gstin_info("NOTAGSTIN")

	def test_a_supplier_already_on_file_is_reused_not_duplicated(self):
		first = purchases.create_supplier("Kochi Distributors", "9400000001")
		again = purchases.create_supplier("Kochi Distributors", "9400000001")
		self.assertEqual(first["name"], again["name"])
		self.assertFalse(again["created"])

	def test_the_list_answers_for_this_branch(self):
		purchases.create({
			"supplier": self._supplier(),
			"items": [{"item_code": "ACC-TGL-A55", "qty": 1, "rate": 150}],
		})
		data = purchases.recent()
		self.assertEqual(data["branch"], self.branch)
		self.assertTrue(data["rows"])

	def test_a_held_bill_can_be_corrected_and_posted(self):
		"""Put aside short of a bill number, taken up again, the quantity and
		rate corrected, and posted — as the same document, not a second one."""
		supplier = self._supplier()
		before = self._qty()
		held = purchases.save_draft({
			"supplier": supplier,
			"items": [{"item_code": "ACC-TGL-A55", "qty": 2, "rate": 150}],
		})

		listed = {r["name"]: r for r in purchases.recent()["rows"]}
		self.assertEqual(listed[held["draft"]]["docstatus"], 0)
		self.assertFalse((listed[held["draft"]]["bill_no"] or "").startswith(
			purchases.HELD_MARKER))

		loaded = purchases.load_draft(held["draft"])
		self.assertEqual(loaded["bill_no"], "")
		self.assertIn("registered", loaded)
		line = loaded["items"][0]
		self.assertIn("gst_rate", line)
		line["qty"], line["rate"] = 3, 160

		done = purchases.create({"supplier": loaded["supplier"], "bill_no": "KD/2026/77",
		                         "items": loaded["items"]}, draft=held["draft"])
		self.assertEqual(done["purchase"], held["draft"])
		invoice = frappe.get_doc("Purchase Invoice", held["draft"])
		self.assertEqual(invoice.docstatus, 1)
		self.assertEqual(invoice.bill_no, "KD/2026/77")
		self.assertEqual(flt(invoice.items[0].qty), 3)
		self.assertEqual(flt(invoice.items[0].rate), 160)
		self.assertEqual(self._qty(), before + 3)

		# Posted, it is no longer something to open and edit.
		with self.assertRaises(frappe.ValidationError):
			purchases.load_draft(held["draft"])
