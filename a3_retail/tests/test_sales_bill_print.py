# Copyright (c) 2026, Acube Innovations Pvt Ltd and contributors
# For license information, please see license.txt
"""The sales invoice, printed as the shop's customers have always been handed it.

The sheet is measured off a myBillBook bill (PT/SL/26-27/2173): the same
bands in the same order, figures without needless paise, the discount at the
foot of the lines, and the bank account beside the terms.
"""

import os

import frappe
from frappe.tests.utils import FrappeTestCase

from a3_retail import print_helpers as ph


def _template() -> str:
	return open(frappe.get_app_path(
		"a3_retail", "templates", "print_formats", "retail_tax_invoice.html"),
		encoding="utf-8").read()


class TestHowFiguresRead(FrappeTestCase):
	def test_whole_rupees_print_without_paise(self):
		self.assertEqual(ph.a3_amount(39999), "39,999")
		self.assertEqual(ph.a3_amount(0, True), "₹ 0")

	def test_paise_print_where_there_are_some(self):
		self.assertEqual(ph.a3_amount(33897.46), "33,897.46")
		self.assertEqual(ph.a3_amount(6101.54, True), "₹ 6,101.54")

	def test_the_amount_in_words_reads_as_the_old_bills_did(self):
		self.assertEqual(ph.a3_rupees_in_words(34999),
		                 "Thirty Four Thousand Nine Hundred Ninety Nine Rupees")

	def test_the_unit_is_pcs(self):
		self.assertEqual(ph.a3_unit("Nos"), "PCS")
		self.assertEqual(ph.a3_unit("Box"), "BOX")

	def test_place_of_supply_is_the_state_s_name(self):
		self.assertEqual(ph.a3_state_name("32-Kerala"), "Kerala")
		self.assertEqual(ph.a3_state_name(""), "")


class TestTheSheet(FrappeTestCase):
	def test_the_bands_are_in_the_bill_s_order(self):
		body = _template()
		body = body[body.index('<div class="mbb">'):]
		order = [body.index(text) for text in (
			"TAX INVOICE", ">ORIGINAL<", "Invoice No.", "BILL TO", "SHIP TO", "S.NO.",
			"Discount", ">TOTAL<", "RECEIVED AMOUNT", "BALANCE AMOUNT", "HSN/SAC",
			"Total Amount (in words)", "Bank Details", "Terms and Conditions",
			"Authorised Signatory For")]
		self.assertEqual(order, sorted(order))

	def test_the_discount_sits_at_the_foot_of_the_lines(self):
		body = _template()
		foot = body[body.index('class="sheet tot-table"'):]
		self.assertLess(foot.index("Discount"), foot.index(">TOTAL<"))
		self.assertNotIn("SUB TOTAL", body)

	def test_it_is_set_in_the_bill_s_own_typeface(self):
		folder = frappe.get_app_path("a3_retail", "public", "fonts")
		for weight in ("Regular", "Medium", "Bold", "Italic"):
			self.assertTrue(os.path.exists(os.path.join(folder, f"Roboto-{weight}.ttf")), weight)
			self.assertIn(f"Roboto-{weight}.ttf", _template())

	def test_the_stacked_tables_are_held_to_their_columns(self):
		self.assertIn(".mbb .items, .mbb .gap, .mbb .tot-table { table-layout: fixed; }",
		              _template())

	def test_the_address_is_read_from_the_record_and_not_the_letter(self):
		"""`address_display` with its breaks stripped printed
		"State Code: 32PIN Code: 695502India"."""
		body = _template()
		self.assertIn("a3_party_address(doc)", body)
		self.assertNotIn("address_display", body[body.index('<div class="mbb">'):])


class TestTheBranchOnTheBill(FrappeTestCase):
	def test_a_branch_can_hold_its_bank_details(self):
		meta = frappe.get_meta("Branch Profile")
		for field in ph.BANK_FIELDS:
			self.assertTrue(meta.has_field(field), field)

	def test_the_bank_box_is_left_out_where_a_branch_has_none(self):
		self.assertIn("{% if has_bank %}", _template())

	def test_the_heading_and_address_come_from_the_branch(self):
		body = _template()
		self.assertIn('profile.get("trade_name")', body)
		self.assertIn('profile.get("address_line1")', body)

	def test_the_patch_gives_every_sales_branch_the_same_heading(self):
		from a3_retail.patches import sales_bill_heading_and_bank as patch

		self.assertEqual(patch.HEADING, "PhoneXpert The Digital store")
		for branch in patch.SALES_BRANCHES:
			profile = ph.a3_branch_profile(branch)
			if not profile:
				continue
			self.assertEqual(profile["trade_name"], patch.HEADING, branch)
			self.assertTrue(profile["bank"]["bank_account_no"], branch)

	def test_a_real_bill_renders(self):
		name = frappe.db.get_value("Sales Invoice", {"docstatus": 1, "is_return": 0}, "name",
		                           order_by="modified desc")
		if not name:
			self.skipTest("no invoice on this site")
		html = frappe.get_print("Sales Invoice", name, print_format="Retail Tax Invoice")
		for band in ("TAX INVOICE", "BILL TO", "RECEIVED AMOUNT", "HSN/SAC",
		             "Authorised Signatory For"):
			self.assertIn(band, html, band)
