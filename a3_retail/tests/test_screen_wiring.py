# Copyright (c) 2026, Acube Innovations Pvt Ltd and contributors
# See license.txt
"""A button on a branch screen must reach something that exists.

Twice now a working screen has shipped with a dead button: the Scheme button on
debit notes called a `setKind` nobody had written, and Import Items called an
`openImport` that a refactor two commits earlier had deleted along with the
dialog it opened. Both failed the same way — silently, in the browser, with the
button doing nothing at all and the server never hearing about it. Python tests
could not see either one because neither screen's Python was wrong.

So the wiring is read here instead: every handler a button dispatches to is
looked up in the scope that would be live when it is pressed.
"""

import os
import re

import frappe
from frappe.tests.utils import FrappeTestCase

# `a3_retail.js` is the desk's, not the branch app's, and leans on Frappe's
# globals rather than the shared file below.
SHARED = "a3_branch.js"
DESK = "a3_retail.js"

# A screen hands a button its work one of two ways.
DISPATCH = re.compile(r'===\s*"[^"]*"\s*\)\s*return\s+([A-Za-z_$][\w$]*)\s*\(')
HANDLER = re.compile(r'addEventListener\(\s*"click"\s*,\s*(?:\(\)|\w+)?\s*=>\s*([A-Za-z_$][\w$]*)\s*\(')

# Called like a function, defined by the language.
BUILT_IN = {"Number", "String", "Boolean", "Array", "Object", "Math", "JSON",
            "Date", "Promise", "Error", "RegExp", "Map", "Set", "parseInt",
            "parseFloat", "isNaN", "fetch", "setTimeout", "clearTimeout",
            "setInterval", "confirm", "alert", "encodeURIComponent",
            "decodeURIComponent", "requestAnimationFrame", "getComputedStyle"}


def _js(name: str) -> str:
	return open(frappe.get_app_path("a3_retail", "public", "js", name), encoding="utf-8").read()


def _screens() -> list[str]:
	folder = frappe.get_app_path("a3_retail", "public", "js")
	return sorted(f for f in os.listdir(folder)
	              if f.startswith("a3_") and f.endswith(".js") and f != DESK)


def _names_in_scope(source: str) -> set:
	"""Everything the file could call by a bare name: declarations and parameters."""
	names = set(re.findall(r"\bfunction\s+([A-Za-z_$][\w$]*)", source))
	names |= set(re.findall(r"\b(?:let|const|var)\s+([A-Za-z_$][\w$]*)", source))
	names |= set(re.findall(r"([A-Za-z_$][\w$]*)\s*(?:=|:)\s*(?:async\s*)?(?:function|\()", source))
	# A callback handed in as an argument is in scope inside its own function.
	for params in re.findall(r"\bfunction\s*[\w$]*\s*\(([^)]*)\)", source):
		for param in params.split(","):
			bare = param.split("=")[0].strip().lstrip(".")
			if re.fullmatch(r"[A-Za-z_$][\w$]*", bare or ""):
				names.add(bare)
	return names


class TestEveryButtonReachesItsWork(FrappeTestCase):
	def test_no_screen_dispatches_to_a_handler_that_was_never_written(self):
		shared = _names_in_scope(_js(SHARED))
		dead = {}
		for screen in _screens():
			source = _js(screen)
			scope = _names_in_scope(source) | shared | BUILT_IN
			called = set(DISPATCH.findall(source)) | set(HANDLER.findall(source))
			missing = sorted(name for name in called if name not in scope)
			if missing:
				dead[screen] = missing
		self.assertEqual(dead, {}, f"buttons that do nothing when pressed: {dead}")

	def test_the_sweep_is_actually_looking_at_something(self):
		"""A guard that matches nothing passes forever. The stock screen is the
		busiest in the app; if the patterns stop matching there, they have
		drifted and this file needs rewriting rather than deleting."""
		source = _js("a3_stock.js")
		found = set(DISPATCH.findall(source)) | set(HANDLER.findall(source))
		self.assertGreater(len(found), 15, "the dispatch patterns no longer match the screens")
		self.assertIn("openImport", found, "Import Items is dispatched from a button")


class TestTheListsReadOnAPhone(FrappeTestCase):
	"""Every listing is a `.bill-table`, and on a phone it is drawn as cards
	of "heading: value" lines. Two halves that have to stay together: the
	script copies the column heading onto each cell, the stylesheet prints
	it. Either one alone leaves the counter with unlabelled rows or with a
	table running off the side of the screen."""

	def test_the_headings_are_copied_onto_the_cells(self):
		shared = _js(SHARED)
		self.assertIn("function labelTableCells", shared)
		self.assertIn('table.bill-table', shared)
		self.assertIn("data-label", shared)
		# and keeps doing it for rows that arrive with the data, not just the
		# ones the page was rendered with
		self.assertIn("MutationObserver", shared)
		self.assertIn("watchTables()", shared)

	def test_the_stylesheet_draws_them(self):
		css = open(frappe.get_app_path(
			"a3_retail", "public", "css", "a3_branch.css")).read()
		phone = css[css.index("@media (max-width: 760px)"):]
		phone = phone[:phone.index("\n@media")]
		self.assertIn("content: attr(data-label)", phone)
		self.assertIn("thead { display: none; }", phone)
		# the tables being keyed into are left as they are
		self.assertIn(":not(.inv-items)", phone)

	def test_the_stock_list_is_the_card_the_counter_knows(self):
		"""Item and count, then sale price beside purchase price — the shape
		of the app the shop used before this one. The desk columns a phone
		has no room for are hidden rather than dropped from the table."""
		js = _js("a3_stock.js")
		for mark in ("c-name", "c-qty", "c-sell", "c-cost", "c-min",
		             "Sale Price", "Purchase Price", "row.selling_rate"):
			self.assertIn(mark, js, mark)
		# the cost column is drawn only for whoever the server sends it to
		self.assertIn("see_costs", js)

		css = open(frappe.get_app_path(
			"a3_retail", "public", "css", "a3_branch.css")).read()
		phone = css[css.index("@media (max-width: 760px)"):]
		phone = phone[:phone.index("\n@media")]
		self.assertIn("td.c-min { display: none; }", phone)
		self.assertIn("grid-template-columns: 1fr 1fr auto", phone)

	def test_the_card_puts_the_money_and_the_standing_on_the_right(self):
		"""Every listing reads like the app the shop came from: what the row
		comes to top right, where it stands under it. Tagged off the heading
		and off the pill in one place, so no screen has to be told which of
		its columns is which."""
		shared = _js(SHARED)
		self.assertIn("function markCardCorner", shared)
		self.assertIn("markCardCorner(row)", shared)
		self.assertIn("c-amount", shared)
		self.assertIn("c-status", shared)

		css = open(frappe.get_app_path(
			"a3_retail", "public", "css", "a3_branch.css")).read()
		phone = css[css.index("@media (max-width: 760px)"):]
		phone = phone[:phone.index("\n@media")]
		self.assertIn("td.c-amount { grid-column: 2; grid-row: 1;", phone)
		self.assertIn("td.c-status { grid-column: 2; grid-row: 2;", phone)

	def test_the_party_list_shows_what_the_party_owes(self):
		"""The one figure the myBillBook Parties screen puts beside a name."""
		js = _js("a3_customers.js")
		self.assertIn("cust-owed", js)
		self.assertIn("row.outstanding", js)
		css = open(frappe.get_app_path(
			"a3_retail", "public", "css", "a3_branch.css")).read()
		self.assertIn(".cust-owed", css)
