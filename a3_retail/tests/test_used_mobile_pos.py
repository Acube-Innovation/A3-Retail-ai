# Copyright (c) 2026, Acube Innovations Pvt Ltd and contributors
# For license information, please see license.txt
"""Selling a used mobile at the counter (`/retail/sales`).

The margin scheme itself is `test_second_hand.py`. This is the counter around
it: the category that puts an item under the scheme, the series its bills
number on, where the purchase price comes from, what the screen is told, and
what a return hands back.
"""

import itertools

import frappe
from frappe.tests.utils import FrappeTestCase
from frappe.utils import flt

from a3_retail.api import pos
from a3_retail.overrides.transactions import MARGIN_ITEM
from a3_retail.utils import used

BRANCH = "PhoneXpert Used PSLA"
ITEM = "USED-TEST-COUNTER"


def _source(*parts: str) -> str:
	return open(frappe.get_app_path("a3_retail", *parts), encoding="utf-8").read()


class UsedCounter(FrappeTestCase):
	"""Administrator standing in at the used counter, with a used model on file."""

	_next = itertools.count(1)

	def setUp(self):
		from unittest import mock

		from a3_retail.api import staff

		if not frappe.db.exists("Branch Profile", {"branch": BRANCH}):
			self.skipTest(f"{BRANCH} is not set up on this site")

		frappe.set_user("Administrator")
		# Stood at the counter by hand rather than through the stored choice:
		# that choice lives in the site's cache, shared with whoever is signed
		# in as Administrator in a browser, and a test must neither move their
		# counter nor be moved by them.
		original = staff._standing_in_at_a_counter

		def at_the_used_counter():
			me = original()
			if me:
				me.branch = BRANCH
			return me

		for name, stand_in in (("_standing_in_at_a_counter", at_the_used_counter),
		                       ("_active_branch", lambda employee: BRANCH)):
			patcher = mock.patch.object(staff, name, stand_in)
			patcher.start()
			self.addCleanup(patcher.stop)
		# The group and the series come from the migration; running the patch
		# here would commit, and a commit mid-class keeps every test's data.
		if not frappe.db.exists("Item Group", used.USED_GROUP):
			self.skipTest("the used-mobile patch has not run on this site")
		self._a_used_model()
		self.customer = frappe.db.get_value("Customer", {}, "name")
		self.seller = self._someone_to_credit()

	@staticmethod
	def _someone_to_credit() -> str:
		"""An assistant at this counter with a Sales Person behind them — a
		bill credited to nobody is refused."""
		name = "Used Counter Tester"
		employee = frappe.db.get_value("Employee", {"employee_name": name}, "name")
		if not employee:
			doc = frappe.new_doc("Employee")
			doc.first_name = name
			doc.employee_name = name
			doc.company = frappe.db.get_single_value("Global Defaults", "default_company")
			doc.date_of_joining = "2024-01-01"
			doc.date_of_birth = "1990-01-01"
			doc.gender = "Male"
			doc.status = "Active"
			doc.branch = BRANCH
			doc.flags.ignore_permissions = True
			doc.flags.ignore_mandatory = True
			doc.insert(ignore_permissions=True)
			employee = doc.name
		if not frappe.db.exists("Sales Person", {"employee": employee}):
			person = frappe.new_doc("Sales Person")
			person.sales_person_name = name
			person.parent_sales_person = frappe.db.get_value(
				"Sales Person", {"is_group": 1}, "name")
			person.employee = employee
			person.enabled = 1
			person.flags.ignore_permissions = True
			person.insert(ignore_permissions=True)
		return employee

	@staticmethod
	def _a_used_model(code=ITEM, group=used.USED_GROUP):
		if not frappe.db.exists("Item", code):
			doc = frappe.new_doc("Item")
			doc.item_code = code
			doc.item_name = "Used phone, counter test"
			doc.item_group = group
			doc.stock_uom = "Nos"
			doc.gst_hsn_code = "85171300"
			doc.is_stock_item = 1
			doc.has_serial_no = 1
			doc.flags.ignore_permissions = True
			doc.insert(ignore_permissions=True)
		return code

	@classmethod
	def _buy(cls, paid=20000.0, item=ITEM) -> str:
		"""Take a handset in at this counter, the way the Stock page does."""
		from a3_retail.api.stock_control import buy_used_device

		while True:
			imei = f"92222222222{next(cls._next):04d}"
			if not frappe.db.exists("Serial No", imei):
				break
		buy_used_device({"item_code": item, "serial_no": imei, "imei": imei,
		                 "paid": paid, "seller": "Rahul Krishnan",
		                 "date": frappe.utils.nowdate()})
		return imei

	def _sell(self, imei, price, **more):
		payload = {
			"customer": self.customer, "mode_of_payment": "Cash",
			"sold_by": self.seller,
			"items": [{"item_code": ITEM, "qty": 1, "rate": price, "serials": [imei]}],
		}
		payload.update(more)
		result = pos.checkout(payload)
		return result, frappe.get_doc("Sales Invoice", result["invoice"])


class TestTheCategory(UsedCounter):
	def test_filing_an_item_under_used_mobile_puts_it_on_the_margin_scheme(self):
		self.assertTrue(frappe.db.get_value("Item", ITEM, "a3_is_margin_scheme"))

	def test_an_item_filed_elsewhere_is_left_alone(self):
		group = frappe.db.get_value(
			"Item Group", {"is_group": 0, "name": ["!=", used.USED_GROUP]}, "name")
		code = self._a_used_model("USED-TEST-NOT-USED", group)
		self.assertFalse(frappe.db.get_value("Item", code, "a3_is_margin_scheme"))

	def test_the_catalogue_tells_the_counter_it_is_used(self):
		self._buy()
		rows = pos.catalogue(query=ITEM)
		self.assertTrue(rows and rows[0]["is_used"])


	def test_the_margin_line_is_not_offered_as_something_to_sell(self):
		codes = [row["item_code"] for row in pos.catalogue(query="margin")]
		self.assertNotIn(MARGIN_ITEM, codes)


class TestTheSeries(UsedCounter):
	def test_a_used_sale_numbers_on_the_used_series(self):
		result, _invoice = self._sell(self._buy(20000), 25000)
		self.assertRegex(result["invoice"], r"^PT/US/26-27/\d+$")

	def test_the_number_fits_what_gst_allows(self):
		result, _invoice = self._sell(self._buy(20000), 25000)
		self.assertLessEqual(len(result["invoice"]), 16)

	def test_an_ordinary_sale_does_not_number_on_it(self):
		doc = frappe.new_doc("Sales Invoice")
		doc.append("items", {"item_code": MARGIN_ITEM, "qty": 1, "rate": 10})
		self.assertIsNone(used.series_for(doc))

	def test_the_series_is_one_the_desk_knows(self):
		options = frappe.get_meta("Sales Invoice").get_field("naming_series").options
		self.assertIn(used.SALE_SERIES, options)
		self.assertIn(used.RETURN_SERIES, options)


class TestTheTax(UsedCounter):
	"""Prices at this shop carry their GST, so the margin does too: 5,000 of
	margin is 4,237.29 of value and 762.71 of tax, and the customer pays the
	25,000 that was agreed."""

	def test_gst_is_on_the_margin_only(self):
		result, invoice = self._sell(self._buy(20000), 25000)
		self.assertAlmostEqual(flt(invoice.grand_total), 25000, places=2)
		self.assertAlmostEqual(result["tax"], 5000 * 18 / 118, places=1)

	def test_no_margin_no_gst(self):
		result, invoice = self._sell(self._buy(25000), 25000)
		self.assertEqual(flt(result["tax"]), 0)
		self.assertAlmostEqual(flt(invoice.grand_total), 25000, places=2)

	def test_sold_at_a_loss_no_gst(self):
		result, invoice = self._sell(self._buy(27000), 25000)
		self.assertEqual(flt(result["tax"]), 0)
		self.assertAlmostEqual(flt(invoice.grand_total), 25000, places=2)
		self.assertFalse([r for r in invoice.items if r.item_code == MARGIN_ITEM])

	def test_the_cost_is_this_handset_s_own_and_not_the_model_s(self):
		cheap, dear = self._buy(15000), self._buy(22000)
		first, _a = self._sell(cheap, 25000)
		second, _b = self._sell(dear, 25000)
		self.assertAlmostEqual(first["tax"], 10000 * 18 / 118, places=1)
		self.assertAlmostEqual(second["tax"], 3000 * 18 / 118, places=1)

	def test_a_loss_on_one_handset_does_not_come_off_another_s_margin(self):
		"""Two of a model on one line: 5,000 over cost and 2,000 under it are
		taxed on 5,000, not on the 3,000 the line made."""
		good, bad = self._buy(20000), self._buy(27000)
		lines = [{"item_code": ITEM, "qty": 2, "rate": 25000, "serials": [good, bad]}]
		quote = pos.used_bill_tax({"items": lines})
		result = pos.checkout({"customer": self.customer, "sold_by": self.seller,
		                       "mode_of_payment": "Cash", "items": lines})
		self.assertAlmostEqual(result["tax"], 5000 * 18 / 118, places=1)
		self.assertAlmostEqual(quote["gst"], result["tax"], places=1)
		self.assertAlmostEqual(result["grand_total"], 50000, places=2)

	def test_a_handset_with_no_cost_falls_back_to_the_buying_price(self):
		imei = self._buy(20000)
		frappe.db.set_value("Serial No", imei, "a3_purchase_cost", 0)
		price = frappe.new_doc("Item Price")
		price.update({"item_code": ITEM, "price_list": "Standard Buying",
		              "price_list_rate": 21000, "buying": 1})
		price.insert(ignore_permissions=True)

		result, _invoice = self._sell(imei, 25000)
		self.assertAlmostEqual(result["tax"], 4000 * 18 / 118, places=1)

	def test_with_no_purchase_price_anywhere_the_sale_is_refused(self):
		imei = self._buy(20000)
		frappe.db.set_value("Serial No", imei, "a3_purchase_cost", 0)
		frappe.db.delete("Item Price", {"item_code": ITEM, "buying": 1})
		with self.assertRaises(frappe.ValidationError) as caught:
			self._sell(imei, 25000)
		self.assertIn("purchase price", str(caught.exception))

	def test_a_discount_comes_off_the_price_before_the_margin_is_measured(self):
		"""1,000 off a 25,000 phone bought at 20,000 leaves 4,000 of margin."""
		result, invoice = self._sell(self._buy(20000), 25000, discount_amount=1000)
		self.assertAlmostEqual(flt(invoice.grand_total), 24000, places=2)
		self.assertAlmostEqual(result["tax"], 4000 * 18 / 118, places=1)


class TestWhatTheCounterIsHeldTo(UsedCounter):
	def test_a_used_phone_without_its_imei_is_refused(self):
		self._buy()
		with self.assertRaises(frappe.ValidationError) as caught:
			pos.checkout({"customer": self.customer, "sold_by": self.seller,
			              "items": [{"item_code": ITEM, "qty": 1, "rate": 25000,
			                         "serials": []}]})
		self.assertIn("IMEI", str(caught.exception))

	def test_a_used_phone_cannot_share_a_bill_with_new_stock(self):
		other = frappe.db.get_value(
			"Item", {"a3_is_margin_scheme": 0, "disabled": 0, "is_sales_item": 1,
			         "name": ["!=", MARGIN_ITEM]}, "name")
		with self.assertRaises(frappe.ValidationError) as caught:
			pos.checkout({"customer": self.customer, "sold_by": self.seller, "items": [
				{"item_code": ITEM, "qty": 1, "rate": 25000, "serials": [self._buy()]},
				{"item_code": other, "qty": 1, "rate": 100, "serials": []}]})
		self.assertIn("on its own", str(caught.exception))

	def test_an_insurer_is_not_recorded_on_a_used_bill(self):
		if not frappe.get_meta("Sales Invoice").has_field("a3_insured_by"):
			self.skipTest("no insurer field on this site")
		insurer = frappe.db.get_value("Insurance Partner", {}, "name")
		if not insurer:
			insurer = pos.add_insurer("Test Insurer")["name"]
		_result, invoice = self._sell(self._buy(20000), 25000, insured_by=insurer)
		self.assertFalse(invoice.a3_insured_by)

	def test_the_screen_hides_the_insurer_on_a_used_bill(self):
		script = _source("public", "js", "a3_pos.js")
		self.assertIn("function paintUsed()", script)
		self.assertIn('insured_by: isUsedBill() ? ""', script)

	def test_the_screen_stops_a_mixed_bill_as_the_item_is_tapped(self):
		script = _source("public", "js", "a3_pos.js")
		self.assertIn("function mixesUsed(item)", script)
		self.assertIn("if (mixesUsed(item)) return;", script)


class TestWhatTheScreenIsTold(UsedCounter):
	def test_the_running_gst_matches_the_bill(self):
		imei = self._buy(20000)
		quote = pos.used_bill_tax({"items": [
			{"item_code": ITEM, "qty": 1, "rate": 25000, "serials": [imei]}]})
		result, _invoice = self._sell(imei, 25000)
		self.assertAlmostEqual(quote["gst"], result["tax"], places=1)
		self.assertAlmostEqual(quote["total"], result["grand_total"], places=1)

	def test_it_is_zero_at_a_loss(self):
		imei = self._buy(27000)
		quote = pos.used_bill_tax({"items": [
			{"item_code": ITEM, "qty": 1, "rate": 25000, "serials": [imei]}]})
		self.assertEqual(quote["gst"], 0)

	def test_it_does_not_hand_the_purchase_price_to_the_browser(self):
		imei = self._buy(20000)
		quote = pos.used_bill_tax({"items": [
			{"item_code": ITEM, "qty": 1, "rate": 25000, "serials": [imei]}]})
		self.assertEqual(sorted(quote), ["gst", "rate", "total", "waiting"])

	def test_before_the_imei_is_picked_it_waits_rather_than_guesses(self):
		self._buy(20000)
		quote = pos.used_bill_tax({"items": [
			{"item_code": ITEM, "qty": 1, "rate": 25000, "serials": []}]})
		self.assertEqual(quote["gst"], 0)
		self.assertEqual(quote["waiting"], [ITEM])

	def test_the_bill_prints_as_the_customer_copy(self):
		result, _invoice = self._sell(self._buy(20000), 25000)
		self.assertIn("Used+Device+Bill", result["print_url"])
		self.assertTrue(result["is_used"])

	def test_a_held_bill_comes_back_at_the_price_that_was_typed(self):
		imei = self._buy(20000)
		held = pos.save_draft({"customer": self.customer, "sold_by": self.seller, "items": [
			{"item_code": ITEM, "qty": 1, "rate": 25000, "serials": [imei]}]})
		bill = pos.load_invoice(held["invoice"])
		self.assertEqual([row["item_code"] for row in bill["items"]], [ITEM])
		self.assertAlmostEqual(bill["items"][0]["rate"], 25000, places=2)
		self.assertTrue(bill["items"][0]["is_used"])


class TestAReturn(UsedCounter):
	def _return(self, invoice, imei):
		from a3_retail.api import returns

		lines = returns.bill_lines(invoice)["lines"]
		made = returns.create({"invoice": invoice, "items": [
			{"item_code": ITEM, "qty": 1, "serials": [imei]}]})
		return lines, made, frappe.get_doc("Sales Invoice", made["credit_note"])

	def test_only_the_handset_is_offered_back_at_what_was_paid(self):
		imei = self._buy(20000)
		result, _invoice = self._sell(imei, 25000)
		lines, _made, _note = self._return(result["invoice"], imei)
		self.assertEqual([row["item_code"] for row in lines], [ITEM])
		self.assertAlmostEqual(lines[0]["rate"], 25000, places=2)

	def test_it_hands_back_the_whole_price_and_the_gst_on_the_margin(self):
		imei = self._buy(20000)
		result, invoice = self._sell(imei, 25000)
		_lines, made, note = self._return(result["invoice"], imei)
		self.assertAlmostEqual(made["amount"], 25000, places=2)
		self.assertAlmostEqual(flt(note.total_taxes_and_charges),
		                       -flt(invoice.total_taxes_and_charges), places=2)

	def test_it_numbers_on_the_used_returns_series(self):
		imei = self._buy(20000)
		result, _invoice = self._sell(imei, 25000)
		_lines, made, _note = self._return(result["invoice"], imei)
		self.assertRegex(made["credit_note"], r"^PT/UR/26-27/\d+$")

	def test_the_handset_is_back_on_the_shelf(self):
		imei = self._buy(20000)
		result, _invoice = self._sell(imei, 25000)
		self._return(result["invoice"], imei)
		self.assertEqual(frappe.db.get_value("Serial No", imei, "status"), "Active")
