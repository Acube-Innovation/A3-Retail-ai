# Copyright (c) 2026, Acube Innovations Pvt Ltd and contributors
# See license.txt
"""The scheme deal, the bill discount, and the two boxes that make a master.

Three things went onto the purchase screen at once and each of them spans the
screen, its script and the builder that posts it. None of the three can be
checked by posting a bill here — every company-backed test on this bench dies in
`ensure_company` — and the branch app has no JS runner, so the same hole that
shipped two dead buttons (`test_screen_wiring`) is the hole these would fall
through.

So the contract is read out of the source: the columns the table promises, the
keys the screen sends against the keys the builder reads, and the fact that a
typed-in brand or category still reaches `_resolve_master` instead of being
dropped on the floor — which is exactly what the old `brand = ""` did to the
"…or a new one" box for however long it was on the screen.
"""

import re

import frappe
from frappe.tests.utils import FrappeTestCase


def _read(*parts: str) -> str:
	return open(frappe.get_app_path("a3_retail", *parts), encoding="utf-8").read()


class TestPurchaseScheme(FrappeTestCase):
	"""What the three layers have to agree about."""

	@classmethod
	def setUpClass(cls):
		# Deliberately not calling super(): this reads files and touches no
		# fixture, so the company the base class builds is not wanted.
		cls.html = _read("www", "retail", "purchase_entry.html")
		cls.js = _read("public", "js", "a3_purchase_entry.js")
		cls.api = _read("api", "purchases.py")
		cls.control = _read("api", "stock_control.py")
		cls.stock_js = _read("public", "js", "a3_stock.js")

	# ------------------------------------------------------------------ table
	def test_free_column_is_in_the_heading_and_the_row(self):
		"""A column added to one and not the other shifts every cell after it.

		The bill table is built in two places — the `<thead>` in the page and the
		row template in `paintLines` — and nothing lines them up but this.
		"""
		head = re.search(r'id="lines">\s*<thead><tr>(.*?)</tr></thead>', self.html, re.S)
		self.assertIsNotNone(head, "the lines table lost its heading row")
		headings = len(re.findall(r"<th", head.group(1)))

		row = re.search(r'body\.innerHTML = state\.lines\.map\(\(l, i\) => `(.*?)`\)\.join',
		                self.js, re.S)
		self.assertIsNotNone(row, "paintLines no longer builds the row from a template")
		cells = len(re.findall(r"<td", row.group(1)))

		self.assertEqual(headings, cells,
		                 f"{headings} headings against {cells} cells in the row")
		self.assertIn("Free", head.group(1), "the free-goods column left the heading")
		self.assertIn('class="free"', row.group(1), "the free-goods box left the row")

	# ------------------------------------------------------------- free goods
	def test_free_quantity_reaches_the_builder(self):
		"""The screen's key and the builder's key are the same word."""
		self.assertIn("free_qty: l.free || 0", self.js,
		              "entryPayload stopped sending the free count")
		self.assertIn('flt(row.get("free_qty"))', self.api,
		              "_build stopped reading the free count")

	def test_the_free_row_is_posted_at_no_cost(self):
		"""Free means free: a second row for the same item, rate nought.

		Priced instead as thirty at a discount, the input GST would be claimed on
		goods the rep never charged for.
		"""
		self.assertRegex(self.api, r'"qty": free_qty,\s*\n\s*"rate": 0,',
		                 "the free row is no longer posted at zero")
		self.assertIn('"allow_zero_valuation_rate": 1', self.api,
		              "a zero-rate row needs this or ERPNext refuses the valuation")

	def test_the_free_row_keeps_its_zero_through_the_save(self):
		"""A bare rate of nought does not survive `calculate_taxes_and_totals`.

		Found by posting one: ERPNext reads an empty rate as "not priced yet"
		and fills it back in off the buying list, so the five free pieces came
		out of the save at full price and on the bill. Carried as a hundred
		percent off, the zero is a figure the document works out rather than one
		it replaces. Nothing in the source alone shows this — only the posted
		document does — so it is pinned here.
		"""
		self.assertIn('"discount_percentage": 100', self.api,
		              "the free row can be re-priced from the buying list again")

	def test_a_scheme_does_not_rewrite_what_the_item_last_cost(self):
		"""`set_buying_rate` must skip the free row.

		Without the guard the zero lands on the Item and the next purchase of it
		opens at nothing — the kind of fault nobody notices until a rep is
		standing there.
		"""
		self.assertRegex(
			self.api,
			r"if flt\(row\.rate\):\s*\n\s*set_buying_rate\(",
			"the free row's zero can reach set_buying_rate again",
		)

	def test_a_free_handset_is_not_stamped_as_costing_nothing(self):
		"""Per-piece cost is spread across the item's rows on the bill.

		Taken off its own row, the five free handsets would each read as having
		cost nothing, and the counter would price them as if they could be given
		away.
		"""
		self.assertIn("landed", self.api, "the per-piece cost is no longer spread")
		self.assertNotRegex(
			self.api,
			r'"a3_purchase_cost": flt\(row\.rate\),',
			"the per-piece cost went back to reading its own row",
		)

	def test_free_pieces_are_counted_in_the_imei_tally(self):
		"""A free handset arrives with a number on its box like any other."""
		self.assertIn("const pieces = (l) =>", self.js, "the pieces() helper went away")
		self.assertIn("l.serials.length !== pieces(l)", self.js,
		              "the IMEI check counts only the charged pieces again")

	def test_a_line_of_nothing_but_free_goods_is_refused(self):
		"""`_build` drops a line with no quantity, so the screen must not send one.

		Silently losing a line off a bill is worse than refusing it, which is
		why this is a message and not a filter.
		"""
		self.assertIn("freeOnly", self.js,
		              "a free-only line can be sent again and silently dropped")

	# --------------------------------------------------------------- discount
	def test_the_discount_travels_from_the_screen_to_the_document(self):
		"""Both boxes, which way round, and the field each ends up in."""
		for box in ("p-disc-pct", "p-disc-amt", "p-disc-on"):
			self.assertIn(box, self.html, f"{box} left the screen")
			self.assertIn(box, self.js, f"nothing reads {box}")

		for key in ("discount_on", "discount_percent", "discount_amount"):
			self.assertIn(key, self.js, f"entryPayload stopped sending {key}")
			self.assertIn(key, self.api, f"the builder stopped reading {key}")

		self.assertIn("additional_discount_percentage", self.api,
		              "a percentage is no longer kept as a percentage")
		self.assertIn("_apply_discount(doc, data)", self.api,
		              "the discount is never applied to the document")

	def test_a_percentage_cannot_exceed_the_whole_bill(self):
		"""The trust boundary: the screen caps it, so the server must too."""
		self.assertIn("percent > 100", self.api, "a discount over 100% is accepted again")
		self.assertIn("percent < 0 or amount < 0", self.api,
		              "a negative discount is accepted again")

	def test_a_held_bill_is_picked_up_the_way_it_was_keyed(self):
		"""The free row folds back, and the discount comes back round the same way.

		Without the fold a held scheme reopens as two rows for one item, and the
		next hold writes four.
		"""
		self.assertIn('paid and not flt(line.rate)', self.api,
		              "load_draft no longer folds the free row back into its line")
		self.assertIn('"discount_percent": flt(doc.additional_discount_percentage)', self.api,
		              "a held bill's discount is not read back")
		self.assertIn("free: i.free_qty || 0", self.js,
		              "the screen does not take the free count off a held bill")

	# ----------------------------------------------------- brand and category
	def test_a_typed_brand_or_category_is_not_dropped(self):
		"""The fault this replaced: `brand = ""` threw the typed name away.

		The "…or a new one" box sat on the purchase screen writing into a
		variable that the next line blanked, so a new make was silently lost on
		every item created with one.
		"""
		self.assertNotIn('brand = ""', self.control,
		                 "a brand that is not on the list is being dropped again")
		self.assertIn('_resolve_master(\n\t\t\t"Brand"', self.control,
		              "the brand no longer goes through the resolver")
		self.assertIn('_resolve_master(\n\t\t"Item Group"', self.control,
		              "the category no longer goes through the resolver")

	def test_an_existing_master_is_matched_however_it_was_typed(self):
		"""Samsung, SAMSUNG and samsung are one brand or the reports stop adding up."""
		self.assertIn("lower(name) = lower(%s)", self.control,
		              "the case-insensitive match went away")

	def test_minting_a_master_needs_the_permission_for_it(self):
		"""A counter picks from the list; only some roles add to it."""
		self.assertIn('frappe.has_permission(doctype, ptype="create")', self.control,
		              "anyone who can add an item can now invent a category")

	def test_both_new_item_forms_offer_the_two_boxes(self):
		"""There are two doors to `create_item` and both have to open.

		The stock workspace types into a datalist; the purchase screen has a box
		beside each list. Either way the typed name has to reach the payload.
		"""
		self.assertIn('id="ni-group-new"', self.html, "the new-category box left the purchase screen")
		self.assertIn('$("ni-group-new").value.trim() || $("ni-group").value', self.js,
		              "the typed category does not win over the list")
		self.assertIn('list="w-group-list"', self.stock_js,
		              "the stock workspace's category box stopped being typable")
		self.assertIn('list="w-brand-list"', self.stock_js,
		              "the stock workspace's brand box stopped being typable")

	# ------------------------------------------------------------- item card
	def test_the_view_popup_is_gated_on_the_same_check_it_enforces(self):
		"""Offered to whoever `item_card` would not refuse, and no one else."""
		api = _read("api", "stock.py")
		self.assertIn("def item_card(", api, "the item card endpoint went away")
		self.assertIn("_may_see_valuation()", api, "the item card stopped checking the role")
		self.assertIn('"see_costs": _may_see_valuation()', self.control,
		              "bootstrap stopped telling the screen who may see costs")
		self.assertIn("(state.boot.can || {}).see_costs", self.stock_js,
		              "the View button is shown to everybody again")
