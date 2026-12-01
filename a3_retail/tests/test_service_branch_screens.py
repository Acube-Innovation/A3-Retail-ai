# Copyright (c) 2026, Acube Innovations Pvt Ltd and contributors
# For license information, please see license.txt
"""The eleven changes the service counter asked for.

Most of these are screen behaviour, and a branch screen has no runtime test
harness — so they are read out of the source the way `test_screen_wiring`
does. Where something crosses into the database (the scanned sticker, the
tray, the complaint) it is tested for real.
"""

import re

import frappe
from frappe.tests.utils import FrappeTestCase

from a3_retail.api.service_pos import job_card_for_scan


def _src(*parts: str) -> str:
	return open(frappe.get_app_path("a3_retail", *parts), encoding="utf-8").read()


class TestGettingToTheRepairScreens(FrappeTestCase):
	"""Items 1, 2 and 9 — the way in."""

	def setUp(self):
		self.side = _src("www", "retail", "_sidebar.html")

	def test_the_dashboard_offers_the_service_counter(self):
		page = _src("www", "retail", "dashboard.html")
		self.assertIn('href="/retail/service"', page)
		# A Sales Only branch has no repair bench to be sent to.
		self.assertIn("me.does_service", page)

	def test_the_repair_screens_sit_under_the_dashboard(self):
		keys = re.findall(r'\n\t\("([a-z_]+)"', self.side)
		self.assertEqual(keys[:3], ["dashboard", "services", "bookings"],
		                 "the two screens a bench lives in are no longer first")

	def test_both_carry_a_shortcut_and_it_is_shown(self):
		rows = dict(re.findall(r'\("(services|bookings)",[^\n]*"(F\d+)"\)', self.side))
		self.assertEqual(rows, {"services": "F2", "bookings": "F3"})
		self.assertIn("<kbd class=\"side-key\">{{ shortcut }}</kbd>", self.side)

	def test_the_navigation_keys_do_not_tread_on_the_counter_s_own(self):
		"""F4 holds a bill, F5 saves a booking, F6 bills and hands over, F9
		is the sales till's. A navigation key that stole one of those would
		be worse than no shortcut."""
		taken = set()
		for page in ("sales.html", "service.html"):
			taken |= set(re.findall(r'<span class="key">(F\d+)</span>',
			                        _src("www", "retail", page)))
		self.assertTrue(taken, "no in-page function keys found to check against")
		self.assertFalse(taken & {"F2", "F3"},
		                 f"a navigation key collides with {taken & {'F2', 'F3'}}")

	def test_the_key_that_fires_is_read_off_the_badge(self):
		"""One place, so the badge and the key cannot drift apart."""
		js = _src("public", "js", "a3_branch.js")
		self.assertIn('querySelectorAll(".side-nav a[data-shortcut]")', js)
		self.assertIn("mountNavShortcuts();", js)

	def test_it_is_one_key_with_no_modifier(self):
		"""Like the F5 and F6 the counter already uses. A function key
		carries no character, so it is safe to fire mid-sentence — which is
		the point, because that is when you want to leave the screen."""
		js = _src("public", "js", "a3_branch.js")
		block = js[js.index("function mountNavShortcuts()"):]
		block = block[:block.index("\n\t}")]
		self.assertIn("event.altKey || event.ctrlKey || event.metaKey || event.shiftKey", block)
		self.assertIn("event.preventDefault()", block)


class TestTheCounterCanTypeWhatItNeeds(FrappeTestCase):
	"""Items 3 and 4 — making a customer and a model without leaving."""

	def setUp(self):
		self.js = _src("public", "js", "a3_service.js")
		self.html = _src("www", "retail", "service.html")

	def test_a_number_nobody_knows_opens_the_boxes(self):
		block = self.js[self.js.index("async function findCustomer()"):]
		block = block[:block.index("\n\tfunction fillCustomer")]
		self.assertIn("openCustomerFields(true)", block)
		# The hint is written across two source lines, so match a piece of it.
		self.assertIn("Nobody on this number yet", block)

	def test_a_customer_found_locks_them_again(self):
		block = self.js[self.js.index("function fillCustomer(found)"):]
		block = block[:block.index("\n\tlet custTimer")]
		self.assertIn("openCustomerFields(false)", block)

	def test_saving_makes_the_customer_from_those_boxes(self):
		block = self.js[self.js.index("async function saveBooking()"):]
		self.assertIn("if (!state.customer && state.newCustomer)", block)
		self.assertIn("a3_retail.api.pos.save_customer", block)

	def test_make_and_model_are_typed_not_picked(self):
		self.assertIn('<input id="d-brand" list="d-brand-list"', self.js)
		self.assertIn('<input id="d-model" list="d-model-list"', self.js)
		self.assertNotIn('<select id="d-brand">', self.js)
		self.assertNotIn('<select id="d-model">', self.js)

	def test_the_save_appears_only_when_it_is_needed(self):
		block = self.js[self.js.index("function offerToAdd(model, brand)"):]
		block = block[:block.index("\n\tasync function saveTypedModel")]
		self.assertIn("state.canAddModel", block, "a counter without the right is not offered it")
		self.assertIn("row.hidden = true", block)

	def test_there_is_no_second_button_for_it(self):
		"""The dialog it used to open is gone, along with its markup."""
		for gone in ("askNewModel", "saveNewModel", "new-model", "model-modal", "dm-save"):
			self.assertNotIn(gone, self.js, gone)
			self.assertNotIn(gone, self.html, gone)


class TestNothingBlocksABookingThatShouldNot(FrappeTestCase):
	"""Items 5 and 8 — the complaint and the three tick boxes."""

	def test_the_complaint_is_optional_in_the_browser(self):
		js = _src("public", "js", "a3_service.js")
		block = js[js.index("async function saveBooking()"):]
		block = block[:block.index("const device = state.device || {};")]
		self.assertNotIn("The complaint is empty", block)
		self.assertNotIn("stop(", block)

	def test_the_complaint_is_optional_on_the_record_too(self):
		"""The browser relenting is no use while the doctype still insists."""
		self.assertFalse(
			frappe.get_meta("Service Job Card").get_field("complaint_description").reqd,
			"complaint_description is still mandatory server-side")

	def test_the_data_question_no_longer_stops_the_counter(self):
		js = _src("public", "js", "a3_service.js")
		self.assertNotIn("Ask about the customer's data", js)

	def test_none_of_the_three_boxes_is_required(self):
		meta = frappe.get_meta("Service Job Card")
		for field in ("data_backup_required", "data_loss_consent", "sim_tray_not_received"):
			self.assertFalse(meta.get_field(field).reqd, field)


class TestTheTray(FrappeTestCase):
	"""Item 7 — asked the other way round, and driving nothing."""

	def test_the_question_is_the_other_way_round(self):
		html = _src("www", "retail", "service.html")
		self.assertIn("SIM tray not received", html)
		self.assertNotIn("SIM tray received", html)

	def test_it_is_recorded(self):
		self.assertTrue(frappe.get_meta("Service Job Card").has_field("sim_tray_not_received"))

	def test_it_no_longer_touches_the_accessory_checklist(self):
		"""It used to put SIM Tray on the list delivery refuses to finish
		without. The counter asked for a note, not a gate."""
		api = _src("api", "service_pos.py")
		block = api[api.index("# The tray is recorded"):]
		block = block[:block.index("\n\tdoc.customer_signature")]
		self.assertNotIn("device_condition_checklist", block)
		self.assertIn("doc.sim_tray_not_received", block)


class TestTheServiceDetailsTiles(FrappeTestCase):
	"""Item 6 — several at a time, and let go of with a double-click."""

	def setUp(self):
		self.js = _src("public", "js", "a3_service.js")
		self.html = _src("www", "retail", "service.html")

	def test_both_grids_take_more_than_one(self):
		for grid in ('$("service-types")', '$("issue-tiles")'):
			self.assertIn(f'{grid}.addEventListener("click"', self.js, grid)
			self.assertIn(f'{grid}.addEventListener("dblclick"', self.js, grid)

	def test_a_double_click_takes_one_away(self):
		block = self.js[self.js.index('$("service-types").addEventListener("dblclick"'):]
		block = block[:block.index("\n\t\t});")]
		self.assertIn("false", block, "the dblclick handler must deselect")

	def test_the_problems_are_tiles_as_well(self):
		self.assertIn('id="issue-tiles"', self.html)
		self.assertIn("function paintIssueTiles()", self.js)

	def test_the_dropdown_stays_and_keeps_in_step(self):
		"""The counter asked to keep it for the long tail."""
		self.assertIn('<select id="issue">', self.html)
		block = self.js[self.js.index('$("issue").addEventListener("change"'):]
		block = block[:block.index("\n\t\t});")]
		self.assertIn("pick(state.issues", block)
		self.assertIn("paintIssueTiles()", block)

	def test_every_picked_problem_reaches_the_job_card(self):
		"""`reported_issues` is a multi-select table, so all of them fit."""
		self.assertIn("issues: state.issues,", self.js)
		self.assertEqual(
			frappe.get_meta("Service Job Card").get_field("reported_issues").fieldtype,
			"Table MultiSelect")

	def test_the_picked_list_is_not_the_catalogue(self):
		"""`state.issues` used to be handed the catalogue from bootstrap, and
		now holds what the counter picked. Assigning both aliases one array,
		and every pick pushes a bare string into the list the cards are drawn
		from — three picks put three blank cards on the end of the grid."""
		self.assertNotIn("state.issues = boot.issues", self.js)
		self.assertIn("state.issueTypes = (boot.issues || []).slice()", self.js)

	def test_the_grid_is_built_once_and_only_toggled_after(self):
		"""Rebuilding it on every pick looked fine and broke the double-click:
		the first click replaced the button, so the second click and the
		dblclick landed on a node no longer in the page and never reached the
		handler. Nothing could be unpicked. Only a real browser showed it."""
		build = self.js[self.js.index("function renderIssueTiles()"):]
		build = build[:build.index("\n\tfunction paintIssueTiles()")]
		self.assertIn("grid.innerHTML", build)

		paint = self.js[self.js.index("function paintIssueTiles()"):]
		paint = paint[:paint.index("\n\t}")]
		self.assertNotIn("innerHTML", paint, "painting must not rebuild the grid")
		self.assertIn("classList.toggle", paint)

	def test_a_card_without_a_name_is_never_drawn(self):
		"""Belt and braces for the same thing: whatever ends up in the list,
		nothing nameless reaches the screen."""
		block = self.js[self.js.index("function renderIssueTiles()"):]
		block = block[:block.index("\n\tfunction paintIssueTiles()")]
		self.assertIn("filter((issue) => issue && issue.issue_name)", block)

	def test_the_problems_sit_in_the_service_type_column(self):
		"""Six tiles left two thirds of that column empty. The problems are
		the same kind of answer, so they are the same kind of card and they
		go in the same column — not as chips somewhere else."""
		col = self.html[self.html.index('<h3>{{ _("Select Service Type") }}</h3>'):]
		col = col[:col.index("</div>\n\n\t\t\t\t\t\t<div class=\"svc-col\">")]
		self.assertIn('id="service-types"', col)
		self.assertIn('id="issue-tiles"', col)
		self.assertNotIn("chip", self.js[self.js.index("function renderIssueTiles()"):
		                                 self.js.index("function renderIssueTiles()") + 900])

	def test_the_first_service_type_is_the_one_that_sets_the_category(self):
		self.assertIn('service_type: state.serviceTypes[0] || "general"', self.js)
		self.assertIn("is-primary", self.js)


class TestBillingAndHandingBackAreOneAction(FrappeTestCase):
	"""Item 10."""

	def setUp(self):
		self.js = _src("public", "js", "a3_service.js")
		self.html = _src("www", "retail", "service.html")

	def test_there_is_one_button(self):
		self.assertIn('id="bill-handover"', self.html)
		for gone in ('id="generate-invoice"', 'id="mark-delivered"'):
			self.assertNotIn(gone, self.html, gone)

	def test_it_bills_first_and_then_asks(self):
		block = self.js[self.js.index("async function billAndHandOver()"):]
		block = block[:block.index("\n\tfunction askDelivery")]
		self.assertLess(block.index("generate_invoice"), block.index("askDelivery()"))

	def test_a_bill_that_will_not_make_stops_the_hand_over(self):
		block = self.js[self.js.index("async function billAndHandOver()"):]
		block = block[:block.index("\n\tfunction askDelivery")]
		self.assertIn("return say(error.message", block,
		              "a phone must not leave on a job card that would not bill")

	def test_pressing_it_twice_bills_once(self):
		"""`create_sales_invoice` hands back the existing bill rather than
		making a second one, which is what makes a retry safe."""
		api = _src("api", "service.py")
		block = api[api.index("def create_sales_invoice"):]
		block = block[:block.index("\n\ndef ")]
		self.assertIn('return {"sales_invoice": doc.sales_invoice, "created": False}', block)


class TestTheScannedSticker(FrappeTestCase):
	"""Item 11 — the label goes to the repair's own page."""

	def test_the_browser_leaves_for_the_booking_page(self):
		js = _src("public", "js", "a3_service.js")
		block = js[js.index("async function lookupDevice(code)"):]
		block = block[:block.index("\n\tfunction paintDevice()")]
		self.assertIn('"/retail/booking?name="', block)
		self.assertNotIn("loadBooking(found)", block)

	def test_a_whole_number_still_resolves(self):
		existing = frappe.db.get_value("Service Job Card", {}, "name")
		if not existing:
			self.skipTest("no job card on this site")
		self.assertEqual(job_card_for_scan(existing), existing)

	def test_the_sticker_code_resolves_to_the_same_card(self):
		"""The barcode carries `26-00053`, not `JC-SVP-26-00053` — a third
		fewer bars, and the only thing a scanner ever sends."""
		from a3_retail.print_helpers import a3_scan_code

		row = frappe.db.get_value("Service Job Card", {}, ["name", "branch"], as_dict=True)
		if not row:
			self.skipTest("no job card on this site")
		code = a3_scan_code(row.name)
		self.assertNotEqual(code, row.name, "the helper should shorten it")
		self.assertEqual(job_card_for_scan(code, row.branch), row.name)

	def test_an_imei_is_never_read_as_a_job_card(self):
		"""Fifteen digits is a handset, and guessing it into a repair would
		open somebody else's job card."""
		self.assertIsNone(job_card_for_scan("358271049813772"))
		self.assertIsNone(job_card_for_scan(""))
		self.assertIsNone(job_card_for_scan("not-a-code"))

	def test_an_ambiguous_code_is_refused(self):
		"""Rather than sending the counter to the wrong repair."""
		api = _src("api", "service_pos.py")
		block = api[api.index("def job_card_for_scan"):]
		block = block[:block.index("\n\ndef ")]
		self.assertIn("len(found) == 1", block)
		self.assertIn("limit=2", block)
