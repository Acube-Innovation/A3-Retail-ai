# Copyright (c) 2026, Acube Innovations Pvt Ltd and contributors
# For license information, please see license.txt
"""The thermal slip, in the printer's own language.

Written as ESC/POS rather than rendered to a PDF, because a thermal printer is
a character device and a PDF needs a driver that can rasterise one. When that
driver is missing or wrong the printer feeds paper until the roll ends, which
has happened twice on this project. Bytes the printer understands cannot fail
that way.
"""

import base64

import frappe
from frappe.tests.utils import FrappeTestCase

from a3_retail.api import receipt as R


def _a_till():
	rows = frappe.db.sql("""
		select u.name, e.branch from `tabUser` u
		join `tabHas Role` r on r.parent = u.name
		join `tabEmployee` e on e.user_id = u.name
		where r.role = 'A3 Branch Staff' and u.enabled = 1
		  and ifnull(e.branch, '') != '' limit 1""", as_dict=True)
	return rows[0] if rows else None


def _a_bill(branch):
	rows = frappe.db.sql("""select name from `tabSales Invoice`
	                        where docstatus = 1 and branch = %s
	                        order by posting_date desc limit 1""",
	                     (branch,), pluck=True)
	return rows[0] if rows else None


class TestTheSlipItself(FrappeTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.till = _a_till()
		cls.bill = _a_bill(cls.till.branch) if cls.till else None

	def setUp(self):
		if not self.bill:
			self.skipTest("no submitted bill at a branch with a till login")
		frappe.set_user(self.till.name)

	def tearDown(self):
		frappe.set_user("Administrator")

	def _bytes(self):
		return base64.b64decode(R.thermal_bytes(self.bill)["data"])

	def test_it_starts_the_printer_and_cuts_the_paper(self):
		raw = self._bytes()
		self.assertTrue(raw.startswith(R.INIT),
		                "without a reset the slip inherits whatever the last "
		                "job left the printer in")
		self.assertTrue(raw.rstrip().endswith(b"\x1dV\x01"),
		                "a receipt that is not cut hangs off the printer and "
		                "the next one prints onto it")

	def test_the_bill_number_and_total_are_on_it(self):
		text = self._bytes().decode("cp437", "replace")
		self.assertIn(self.bill, text)
		self.assertIn("TAX INVOICE", text)
		self.assertIn("TOTAL", text)

	def test_a_draft_is_refused(self):
		draft = frappe.db.get_value("Sales Invoice", {"docstatus": 0}, "name")
		if not draft:
			self.skipTest("no draft on this site")
		with self.assertRaises(frappe.ValidationError):
			R.thermal_bytes(draft)

	def test_another_branch_bill_is_refused(self):
		other = frappe.db.sql("""select name from `tabSales Invoice`
		                         where docstatus = 1 and ifnull(branch,'') != ''
		                           and branch != %s limit 1""",
		                      (self.till.branch,), pluck=True)
		if not other:
			self.skipTest("only one branch has bills on this site")
		with self.assertRaises(frappe.PermissionError):
			R.thermal_bytes(other[0])


class TestItFitsTheRoll(FrappeTestCase):
	"""A 3 inch roll takes 48 characters, a 2 inch roll 32."""

	def test_the_two_widths_are_known(self):
		self.assertEqual(R.WIDTHS["3 inch"], 48)
		self.assertEqual(R.WIDTHS["2 inch"], 32)

	def test_a_label_and_its_figure_sit_at_opposite_margins(self):
		line = R._pairtext("Total", "450.00", 48)
		self.assertEqual(len(line), 48)
		self.assertTrue(line.startswith("Total"))
		self.assertTrue(line.endswith("450.00"))

	def test_the_columns_always_add_up_to_the_width(self):
		for width in (32, 48):
			row = R._columns("A VERY LONG ITEM NAME INDEED", "1.00",
			                 "1,234.00", "1,234.00", width)
			self.assertEqual(len(row), width,
			                 "a row wider than the roll wraps and the figures "
			                 "stop lining up")

	def test_long_text_is_wrapped_not_cut(self):
		lines = R._wrap("one two three four five six seven eight nine", 20)
		self.assertTrue(all(len(line) <= 20 for line in lines))
		self.assertEqual(" ".join(lines),
		                 "one two three four five six seven eight nine")


class TestItIsNeverAPdf(FrappeTestCase):
	def test_the_browser_sends_it_raw(self):
		js = open(frappe.get_app_path("a3_retail", "public", "js", "a3_branch.js"),
		          encoding="utf-8").read()
		self.assertIn('toAgent(printer, "raw", slip.data, invoice)', js,
		              "sent as a document it would go through a driver, which "
		              "is the thing this avoids")

	def test_printing_on_submit_never_opens_a_dialogue_unbidden(self):
		"""The ordinary print path is reachable, but only past the kiosk tick.

		On a till started with --kiosk-printing that path prints silently, so
		it is the right thing to use there. Anywhere else it would open a
		dialogue by itself after every sale, so the tick has to be checked
		first and the check has to refuse.
		"""
		js = open(frappe.get_app_path("a3_retail", "public", "js", "a3_branch.js"),
		          encoding="utf-8").read()
		block = js[js.index("async function printReceipt"):]
		block = block[:block.index("\n\t/**")]
		guard = block.index('if (defaultKind() !== "Thermal") return false;')
		dialogue = block.index("printViaDialog")
		self.assertLess(guard, dialogue,
		                "the till's own answer has to be checked before the "
		                "dialogue path can be reached")

class TestATillWithNoHelper(FrappeTestCase):
	"""Windows tills have no helper yet, and most Linux ones will not at first.

	Chrome started with --kiosk-printing already prints without asking, so the
	slip can still come out by itself there. Nothing else may assume it: a
	print dialogue opening by itself after every sale is worse than pressing
	Print.
	"""

	def _js(self):
		return open(frappe.get_app_path("a3_retail", "public", "js", "a3_branch.js"),
		            encoding="utf-8").read()

	def test_nothing_prints_by_itself_unless_the_till_was_told(self):
		js = self._js()
		block = js[js.index("async function printReceipt"):]
		block = block[:block.index("\n\t/**")]
		self.assertIn('if (defaultKind() !== "Thermal") return false;', block,
		              "without the helper, and without this till saying its "
		              "default printer is the thermal one, submitting a sale "
		              "must print nothing and open nothing")

	def test_the_answers_live_on_the_machine_not_the_server(self):
		js = self._js()
		self.assertIn('KIOSK_KEY = "a3.kioskPrinting"', js)
		self.assertIn('KIND_KEY = "a3.defaultPrinterKind"', js,
		              "which printer Windows calls the default is a fact "
		              "about one computer")
		self.assertIn("window.localStorage", js,
		              "how Chrome was started is a fact about one computer, "
		              "which the server cannot know")

	def test_a_blocked_localstorage_is_treated_as_off(self):
		js = self._js()
		block = js[js.index("function remembered(key)"):]
		block = block[:block.index("function remember(")]
		self.assertIn("catch (err)", block)
		self.assertIn('return "";', block,
		              "a till with storage blocked must not start printing by "
		              "itself on a guess")

	def test_the_screen_asks_only_the_two_things_a_kiosk_till_needs(self):
		js = open(frappe.get_app_path("a3_retail", "public", "js", "a3_settings.js"),
		          encoding="utf-8").read()
		self.assertIn("function paintTill", js)
		self.assertIn("kiosk-on", js, "whether printing here is silent")
		self.assertIn("kiosk-kind", js, "and what kind the default printer is")

class TestTheRepairBenchGetsBothPapers(FrappeTestCase):
	"""Booking a handset in needs two pieces of paper on two printers.

	The acknowledgement on the 80mm roll for the customer, the sticker on the
	label printer for the handset. Waiting for somebody to press two buttons
	is how a device reaches the shelf untagged.
	"""

	def _service(self):
		return open(frappe.get_app_path("a3_retail", "public", "js", "a3_service.js"),
		            encoding="utf-8").read()

	def _branch(self):
		return open(frappe.get_app_path("a3_retail", "public", "js", "a3_branch.js"),
		            encoding="utf-8").read()

	def test_both_formats_already_exist_and_are_not_reinvented(self):
		source = open(frappe.get_app_path("a3_retail", "setup", "print_formats.py"),
		              encoding="utf-8").read()
		self.assertIn('"Job Card Receipt (Thermal)"', source)
		self.assertIn('"Job Card Label"', source)
		js = self._service()
		self.assertIn('"Job Card Receipt (Thermal)"', js)

	def test_the_slip_and_the_tag_go_to_different_printers(self):
		js = self._service()
		block = js[js.index("async function bookingPapers"):]
		block = block[:block.index("\n\tasync function generateInvoice")]
		self.assertIn('"Thermal")', block)
		self.assertIn('"Label")', block)

	def test_they_are_sent_together_not_one_after_the_other(self):
		block = self._service()
		block = block[block.index("async function bookingPapers"):]
		self.assertIn("Promise.all", block,
		              "the sticker must not wait for the roll")

	def test_the_dialogue_opens_only_if_neither_printed(self):
		js = self._service()
		block = js[js.index("async function bookingPapers"):]
		block = block[:block.index("\n\tasync function generateInvoice")]
		guard = block.index("if (slip || tag)")
		fallback = block.index("A3.printDoc(result.print_url)")
		self.assertLess(guard, fallback,
		                "a till that printed silently must not also be shown "
		                "a dialogue it did not ask for")

	def test_a_caller_can_name_the_printer_kind(self):
		js = self._branch()
		self.assertIn("async function printSilently(parts, kind)", js,
		              "guessing the kind from the format cannot send two "
		              "documents to two different printers")
		self.assertIn("printSilently,", js, "and it has to be exported")

class TestAKioskTillHasOnlyOneDestination(FrappeTestCase):
	"""Kiosk printing sends every job to the machine's default printer.

	So at a bench whose default is the sticker printer, pressing Print on the
	A4 sheet would put the sheet on the sticker roll and empty it. There is no
	way to choose a second printer from a browser, so the only honest thing is
	to refuse and say why.
	"""

	def _js(self):
		return open(frappe.get_app_path("a3_retail", "public", "js", "a3_branch.js"),
		            encoding="utf-8").read()

	def test_a_document_of_another_kind_is_not_sent_to_the_default(self):
		js = self._js()
		block = js[js.index("\n\tfunction printDoc(options)"):]
		block = block[:block.index("\n\tfunction printViaDialog")]
		guard = block.index("if (only && wanted !== only)")
		dialogue = block.index("printViaDialog(options)")
		self.assertLess(guard, dialogue,
		                "the mismatch has to be caught before anything is sent")

	def test_it_is_opened_rather_than_lost(self):
		js = self._js()
		block = js[js.index("\n\tfunction printDoc(options)"):]
		block = block[:block.index("\n\tfunction printViaDialog")]
		self.assertIn("viewDoc(options)", block,
		              "refusing to print must not mean losing the document")
		self.assertIn("toast(", block, "and the counter has to be told why")

	def test_a_till_that_is_not_in_kiosk_mode_is_unaffected(self):
		"""defaultKind() answers empty unless kiosk printing is on, so every
		till that has not been set up behaves exactly as it always did."""
		js = self._js()
		block = js[js.index("function defaultKind()"):]
		block = block[:block.index("function setDefaultKind")]
		self.assertIn("kioskPrinting() ?", block)
		self.assertIn(': ""', block)
