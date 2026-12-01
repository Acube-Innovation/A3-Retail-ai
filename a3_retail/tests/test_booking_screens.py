# Copyright (c) 2026, Acube Innovations Pvt Ltd and contributors
# For license information, please see license.txt
"""The two service screens, after they were rebuilt to fit a shop's monitor.

Neither has a runtime test harness — a branch screen can only be seen in a
browser, so a button wired to a function nobody defined ships silently. These
guard the things that would actually break, by reading the source the way
`test_screen_wiring` does.

The column count is the one worth having most. A bookings row is built in four
places — the headings, the row template, the loading skeleton and the empty
cell's colspan — and nothing but agreement between them keeps the table
square. Add a column to one and the table shears.
"""

import re

import frappe
from frappe.tests.utils import FrappeTestCase


def _src(*parts: str) -> str:
	return open(frappe.get_app_path("a3_retail", *parts), encoding="utf-8").read()


class TestTheBookingsListIsSquare(FrappeTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.html = _src("www", "retail", "bookings.html")
		cls.js = _src("public", "js", "a3_bookings.js")

	def _labels(self):
		block = re.search(r"for label in \[(.*?)\]", self.html, re.S).group(1)
		return [l.strip().strip('"') for l in block.replace("\n", " ").split(",") if l.strip()]

	def _row(self):
		return re.search(
			r'\$\("rows"\)\.innerHTML = data\.rows\.map\(\(row\) => `(.*?)`\)\.join\(""\);',
			self.js, re.S).group(1)

	def test_the_four_places_agree_on_how_many_columns_there_are(self):
		wanted = len(self._labels())
		self.assertEqual(len(re.findall(r"<td\b", self._row())), wanted,
		                 "the row template has a different number of cells than "
		                 "the table has headings")
		self.assertEqual(int(re.search(r"repeat\((\d+)\)", self.js).group(1)), wanted,
		                 "the loading skeleton draws a different width")
		for span in set(re.findall(r'colspan="(\d+)"', self.js)):
			self.assertEqual(int(span), wanted,
			                 "an empty-state cell spans the wrong number of columns")

	def test_the_phone_and_the_imei_have_no_column_of_their_own(self):
		"""Each was a second fact about a column already there, and together
		they were what pushed the row off the side of the screen."""
		labels = self._labels()
		self.assertNotIn("Phone", labels)
		self.assertNotIn("IMEI", labels)

	def test_but_both_are_still_on_the_row(self):
		row = self._row()
		self.assertIn("row.customer_mobile", row, "the phone rides under the customer")
		self.assertIn("row.imei_1", row, "the IMEI rides under the device")
		self.assertIn("row.repair_category", row, "the category rides under the complaint")

	def test_a_date_is_stacked_rather_than_run_together(self):
		self.assertIn("function stacked", self.js)
		row = self._row()
		self.assertIn("stacked(row.received_on)", row)
		self.assertIn("stacked(row.estimated_delivery_date", row)

	def test_the_bills_list_keeps_its_own_look(self):
		"""The new rules hang off `bkg-table`, which only this page's table
		carries, so widening a column here cannot narrow one over there."""
		self.assertIn('class="bill-table bkg-table"', self.html)
		css = _src("public", "css", "a3_branch.css")
		sticky = [line for line in css.splitlines()
		          if "position: sticky" in line and "table" in line]
		for line in sticky:
			if "bill-table" in line:
				self.assertIn("bkg-table", line,
				              "a sticky column rule escaped onto every table")


class TestTheRepairScreen(FrappeTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.js = _src("public", "js", "a3_booking.js")
		cls.html = _src("www", "retail", "booking.html")

	def test_the_full_record_opens_and_shuts(self):
		self.assertIn('id="open-record"', self.js)
		self.assertIn('id="record-close"', self.js)
		# Escape is the shared handler's job, and it only knows `.modal`.
		self.assertIn('class="modal bk-record"', self.js,
		              "without the shared class Escape would not close it")

	def test_the_backdrop_closes_it_too(self):
		block = self.js[self.js.index('if ($("record-modal"))'):]
		block = block[:block.index("\n\t\tif (")]
		self.assertIn("event.target === $(\"record-modal\")", block,
		              "clicking the sheet itself must not close it")

	def test_one_filled_button_and_the_rest_folded_away(self):
		"""The screen's whole point is the next action, so there is exactly
		one of it and anything needing a reason is not it."""
		self.assertIn("steps.find((step) => !step.needs_reason)", self.js)
		self.assertIn('stepButton(main, "btn bk-go")', self.js)

	def test_the_quick_repair_list_never_offers_the_step_being_taken(self):
		block = self.js[self.js.index("function paintAlso(taking)"):]
		block = block[:block.index("\n\t/**")]
		self.assertIn("step.status !== taking", block)

	def test_skip_and_save_puts_the_step_being_taken_first(self):
		block = self.js[self.js.index("async function skipAndSave()"):]
		block = block[:block.index("\n\t}") + 3]
		self.assertIn("const order = [status].concat(", block,
		              "the order sent is the order recorded, so the step the "
		              "dialogue was opened for has to lead")
		self.assertIn("bookings.quick_advance", block)

	def test_the_dialogue_asks_who_and_when_together(self):
		self.assertIn('class="stage-top"', self.html)
		self.assertIn('id="stage-tech"', self.html)
		self.assertIn('id="stage-when"', self.html)

	def test_printing_from_here_still_goes_through_the_shared_path(self):
		"""Whatever the layout does, a print has to keep its chance of being
		silent — `A3.printDoc` is what knows about the till's printer."""
		self.assertIn("A3.printDoc", self.js)
		self.assertIn("printSilently", _src("public", "js", "a3_branch.js"))
