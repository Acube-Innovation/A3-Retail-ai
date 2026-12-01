# Copyright (c) 2026, Acube Innovations Pvt Ltd and contributors
# For license information, please see license.txt
"""The owner's half of the settings screen, and the numbering behind it.

Two things here are worth more than the rest. A bill number that repeats
under one GSTIN is the failure this app has already had once, so the counter
is only ever allowed to move forward. And a till that can step into another
till does so without a password, which makes that list a permission — so it
is written in one place, by one role, and checked on the way in rather than
by hiding a panel.
"""

import frappe
from frappe.tests.utils import FrappeTestCase

from a3_retail.api import settings
from a3_retail.utils import mbb_series


def _src(*parts: str) -> str:
	return open(frappe.get_app_path("a3_retail", *parts), encoding="utf-8").read()


def _a_till_user() -> str | None:
	return frappe.db.get_value("Employee",
	                           {"user_id": ("like", "%@phonexpert.in"), "status": "Active"},
	                           "name")


class TestOnePrefixPerKindOfCounter(FrappeTestCase):
	def test_the_prefix_lives_on_the_branch_now(self):
		"""It used to be a dictionary in the source, so a new counter needed a
		deploy before it could have a series at all."""
		self.assertTrue(frappe.get_meta("Branch Profile").has_field("invoice_prefix"))

	def test_what_the_shop_sets_beats_what_shipped(self):
		branch = "PhoneXpert Sales PSLA"
		name = frappe.db.get_value("Branch Profile", {"branch": branch}, "name")
		was = frappe.db.get_value("Branch Profile", name, "invoice_prefix")
		self.addCleanup(frappe.db.set_value, "Branch Profile", name, "invoice_prefix", was)
		self.addCleanup(frappe.clear_cache, doctype="Branch Profile")

		frappe.db.set_value("Branch Profile", name, "invoice_prefix", "ZZ")
		frappe.clear_cache(doctype="Branch Profile")
		doc = frappe._dict(doctype="Sales Invoice", branch=branch, is_return=0)
		self.assertEqual(mbb_series._prefix(doc), "ZZ")

	def test_the_shipped_mapping_is_still_the_fallback(self):
		"""A branch whose field is empty must keep numbering exactly as it did
		yesterday, not fall back to SINV-."""
		self.assertIn("PREFIX_BY_BRANCH.get(branch)", _src("utils", "mbb_series.py"))

	def test_counters_of_a_kind_share_one_running_number(self):
		"""Two tills of the same kind on separate sequences would sooner or
		later issue the same bill number under one GSTIN."""
		by_prefix = {}
		for row in frappe.get_all("Branch Profile",
		                          fields=["branch", "invoice_prefix"]):
			if row.invoice_prefix:
				by_prefix.setdefault(row.invoice_prefix, []).append(row.branch)
		self.assertIn("PT", by_prefix)
		for prefix, branches in by_prefix.items():
			kinds = {b.split()[1] for b in branches}
			self.assertEqual(len(kinds), 1,
			                 f"{prefix} is shared by different kinds of counter: {branches}")

	def test_an_amended_bill_keeps_its_number_on_any_prefix(self):
		"""`SV/SL/26-27/41` has to amend like `PT/…` does, inside the sixteen
		characters GST allows."""
		for prefix in ("PT", "PD", "SV"):
			source = f"{prefix}/SL/{mbb_series.FY}/41"
			doc = frappe._dict(doctype="Sales Invoice", name=None, amended_from=source)
			mbb_series.autoname(doc)
			self.assertEqual(doc.name, f"{prefix}/SL/{mbb_series.FY_SHORT}/41-1")
			self.assertLessEqual(len(doc.name), 16, doc.name)


class TestTheCounterOnlyGoesForward(FrappeTestCase):
	def setUp(self):
		if not (frappe.db.get_value("Branch Profile", {"invoice_prefix": "PT"}, "branch")):
			self.skipTest("no branch on PT")

	def test_setting_it_back_is_refused(self):
		"""Two bills with one number under one GSTIN is the whole reason the
		series arrangement exists."""
		series = f"PT/SL/{mbb_series.FY}/"
		current = frappe.db.sql("select current from tabSeries where name = %s", series)
		if not current:
			self.skipTest("PT has not issued anything yet")
		now = int(current[0][0] or 0)

		with self.assertRaises(frappe.ValidationError):
			settings._raise_counter("PT", max(1, now - 5))

		after = frappe.db.sql("select current from tabSeries where name = %s", series)
		self.assertEqual(int(after[0][0] or 0), now, "the counter moved anyway")

	def test_a_prefix_has_to_look_like_one(self):
		for bad in ("", "p", "toolongone", "P1", "pt/sl"):
			with self.assertRaises(frappe.ValidationError, msg=bad):
				settings.save_numbering("PhoneXpert Sales PSLA", bad)


class TestASharedCounterIsShownAsShared(FrappeTestCase):
	"""Sales PSLA, Sales UK and Sales VLD are one running number. Listed per
	branch, somebody moves "Sales UK's counter" without realising they have
	moved Parassala's too."""

	def setUp(self):
		frappe.set_user("sreejithvenugopalsv@gmail.com")
		self.addCleanup(frappe.set_user, "Administrator")
		self.series = {row["prefix"]: row for row in settings.admin_overview()["series"]}

	def test_the_number_is_listed_per_series_not_per_branch(self):
		self.assertTrue(self.series, "no series listed at all")
		for prefix, row in self.series.items():
			self.assertIn("current", row)
			self.assertIn("branches", row)
			self.assertEqual(row["shared"], len(row["branches"]) > 1, prefix)

	def test_the_counters_that_share_one_are_named(self):
		pt = self.series.get("PT")
		if not pt:
			self.skipTest("nothing on PT")
		self.assertTrue(pt["shared"])
		self.assertGreater(len(pt["branches"]), 1)
		for branch in pt["branches"]:
			self.assertEqual(
				frappe.db.get_value("Branch Profile", {"branch": branch}, "invoice_prefix"),
				"PT")

	def test_the_current_number_is_shown_not_only_the_next(self):
		for prefix, row in self.series.items():
			self.assertEqual(row["next_number"], f"{row['series']}{row['current'] + 1}")

	def test_moving_one_says_who_else_moved(self):
		"""So the person who moved it finds out at once, not from an auditor.

		On a throwaway prefix, never a real one: a counter cannot be wound
		back, so a test that nudged `PT` would leave a hole in the shop's
		bill numbers every time it ran — and a missing invoice number is
		exactly what an auditor asks about.
		"""
		prefix, branches = self._a_throwaway_series()
		out = settings.save_counter(prefix, 7)
		self.assertEqual(sorted(out["branches"]), sorted(branches))
		self.assertEqual(out["current"], 7)
		self.assertEqual(out["next_number"], f"{prefix}/SL/{mbb_series.FY}/8")

	def test_it_still_refuses_to_go_backwards(self):
		prefix, _ = self._a_throwaway_series()
		settings.save_counter(prefix, 7)
		with self.assertRaises(frappe.ValidationError):
			settings.save_counter(prefix, 3)

	def _a_throwaway_series(self):
		"""Point one branch at a prefix nothing has ever billed on, and put
		it back afterwards — including the series row itself."""
		prefix = "ZQ"
		branch = frappe.db.get_value("Branch Profile", {"invoice_prefix": "PT"}, "name")
		if not branch:
			self.skipTest("no branch to borrow")
		was = frappe.db.get_value("Branch Profile", branch, "invoice_prefix")
		name = frappe.db.get_value("Branch Profile", branch, "branch")

		# `save_counter` commits, so the branch sitting on this throwaway
		# prefix is already on disk by the time the test ends — the undo has
		# to commit too, or the rollback that follows discards the undo and
		# keeps the change. Cleanups run last-registered-first, so the commit
		# is registered first and therefore runs last.
		self.addCleanup(frappe.db.commit)
		self.addCleanup(frappe.db.sql,
		                "delete from tabSeries where name = %s",
		                f"{prefix}/SL/{mbb_series.FY}/")
		self.addCleanup(frappe.clear_cache, doctype="Branch Profile")
		self.addCleanup(frappe.db.set_value, "Branch Profile", branch,
		                "invoice_prefix", was, update_modified=False)

		frappe.db.set_value("Branch Profile", branch, "invoice_prefix", prefix,
		                    update_modified=False)
		frappe.clear_cache(doctype="Branch Profile")
		return prefix, [name]

	def test_a_prefix_nobody_is_on_is_refused(self):
		with self.assertRaises(frappe.ValidationError):
			settings.save_counter("QX", 10)

	def test_the_screen_warns_that_a_shared_series_moves_together(self):
		js = _src("public", "js", "a3_settings.js")
		block = js[js.index("function paintNumbering()"):]
		block = block[:block.index("\n\tfunction sharedWith")]
		self.assertIn("Shares its number with", block)
		self.assertIn("moving it moves every counter on it", block)
		self.assertIn("Counter is at", block)


class TestPrintersAreSetByTheOwner(FrappeTestCase):
	"""A queue name only means something on the machine it is plugged into,
	so the two halves meet in the middle: the till reports what it can see,
	the owner assigns the types."""

	def setUp(self):
		frappe.set_user("sreejithvenugopalsv@gmail.com")
		self.addCleanup(frappe.set_user, "Administrator")
		self.branch = frappe.db.get_value("Branch Profile", {"site": "VLD"}, "branch")
		if not self.branch:
			self.skipTest("no Vellarada branch on this site")

	def test_the_owner_can_read_any_branch_s_printers(self):
		out = settings.admin_printers(self.branch)
		self.assertEqual(out["branch"], self.branch)
		self.assertIn("printers", out)
		self.assertIn("seen", out)

	def test_a_branch_that_is_not_there_is_refused(self):
		with self.assertRaises(frappe.ValidationError):
			settings.admin_printers("Nowhere At All")

	def test_adding_one_and_taking_it_away(self):
		made = settings.save_admin_printer(self.branch, {
			"printer_label": "Test sticker", "printer_type": "Label",
			"queue": "TEST-ZPL", "direct_print": 1, "copies": 1})
		self.addCleanup(lambda: frappe.db.exists("Branch Printer", made["name"])
		                and settings.remove_admin_printer(made["name"]))
		self.assertTrue(made["name"])
		queues = [p["queue"] for p in settings.admin_printers(self.branch)["printers"]]
		self.assertIn("TEST-ZPL", queues)

		settings.remove_admin_printer(made["name"])
		queues = [p["queue"] for p in settings.admin_printers(self.branch)["printers"]]
		self.assertNotIn("TEST-ZPL", queues)

	def test_a_printer_needs_a_kind_and_a_queue(self):
		for bad in ({"printer_label": "x", "queue": "Q"},                 # no kind
		            {"printer_label": "x", "printer_type": "Label"},      # no queue
		            {"printer_type": "Label", "queue": "Q"}):             # no label
			with self.assertRaises(frappe.ValidationError):
				settings.save_admin_printer(self.branch, bad)

	def test_a_printer_cannot_be_moved_to_another_branch_by_accident(self):
		made = settings.save_admin_printer(self.branch, {
			"printer_label": "Test A4", "printer_type": "A4",
			"queue": "TEST-A4", "direct_print": 1})
		self.addCleanup(settings.remove_admin_printer, made["name"])
		other = frappe.db.get_value("Branch Profile",
		                            {"branch": ("!=", self.branch)}, "branch")
		with self.assertRaises(frappe.ValidationError):
			settings.save_admin_printer(other, {"name": made["name"],
			                                    "printer_label": "Test A4",
			                                    "printer_type": "A4", "queue": "X"})

	def test_a_till_reports_only_names(self):
		"""Nothing is trusted from a till beyond a list of printer names."""
		frappe.set_user("slp@phonexpert.in")
		out = settings.seen_printers(["HP LaserJet", "  ", "TVS RP3200"], till="Windows")
		self.assertEqual(out["queues"], ["HP LaserJet", "TVS RP3200"])

	def test_a_till_cannot_set_another_branch_s_printers(self):
		frappe.set_user("slp@phonexpert.in")
		with self.assertRaises(frappe.PermissionError):
			settings.save_admin_printer(self.branch, {"printer_label": "x",
			                                          "printer_type": "A4",
			                                          "queue": "Q"})

	def test_only_the_till_itself_can_say_what_it_sees(self):
		js = open(frappe.get_app_path("a3_retail", "public", "js", "a3_settings.js"),
		          encoding="utf-8").read()
		self.assertIn("A3.agentPrinters()", js)
		self.assertIn("seen_printers", js)

	def test_a4_is_sent_as_a_document_and_the_rest_raw(self):
		"""A sticker and a slip are the printer's own language; an A4 sheet
		is a document the driver lays out."""
		js = open(frappe.get_app_path("a3_retail", "public", "js", "a3_settings.js"),
		          encoding="utf-8").read()
		self.assertIn('send_raw: kind === "A4" ? 0 : 1', js)


class TestOnlyTheOwnerReachesTheOtherBranches(FrappeTestCase):
	"""The panel is hidden for everyone else, but hiding is a courtesy."""

	def setUp(self):
		self.till = frappe.db.get_value("Employee", {"user_id": "slp@phonexpert.in"}, "user_id")
		if not self.till:
			self.skipTest("no till login on this site")
		self.addCleanup(frappe.set_user, "Administrator")

	def test_a_till_cannot_read_every_branch(self):
		frappe.set_user(self.till)
		with self.assertRaises(frappe.PermissionError):
			settings.admin_overview()

	def test_a_till_cannot_renumber_a_branch(self):
		frappe.set_user(self.till)
		with self.assertRaises(frappe.PermissionError):
			settings.save_numbering("PhoneXpert Sales PSLA", "ZZ")

	def test_a_till_cannot_move_a_counter(self):
		frappe.set_user(self.till)
		with self.assertRaises(frappe.PermissionError):
			settings.save_counter("PT", 99999)

	def test_a_till_cannot_widen_its_own_access(self):
		frappe.set_user(self.till)
		with self.assertRaises(frappe.PermissionError):
			settings.save_till_access(_a_till_user(), ["PhoneXpert Sales UK"])

	def test_a_till_is_told_it_is_not_an_admin_rather_than_shown_a_panel(self):
		frappe.set_user(self.till)
		self.assertFalse(settings.may_administer())

	def test_every_writing_endpoint_names_the_guard_where_it_can_be_seen(self):
		"""`setup/audit.py` reads the source of anything that saves past
		permissions and wants the guard in the function it is reading."""
		source = _src("api", "settings.py")
		for fn in ("def save_numbering", "def save_counter", "def save_branch",
		           "def save_service_rules", "def save_till_access", "def admin_overview"):
			block = source[source.index(fn):]
			block = block[:block.index("\n@frappe.whitelist()")
			              if "\n@frappe.whitelist()" in block else len(block)]
			self.assertIn('require_role("A3 Retail Admin")', block, fn)


class TestATillCanStepIntoAnother(FrappeTestCase):
	def setUp(self):
		self.employee = frappe.db.get_value("Employee", {"user_id": "slu@phonexpert.in"}, "name")
		if not self.employee:
			self.skipTest("no Sales UK till on this site")
		self.was = frappe.db.get_value("Employee", self.employee, "a3_extra_counters")
		self.addCleanup(frappe.db.set_value, "Employee", self.employee,
		                "a3_extra_counters", self.was)
		self.addCleanup(frappe.set_user, "Administrator")

	def test_the_field_exists_to_hold_the_grant(self):
		self.assertTrue(frappe.get_meta("Employee").has_field("a3_extra_counters"))

	def test_a_granted_till_turns_up_in_the_dropdown(self):
		from a3_retail.api.staff import permitted_branches

		settings.save_till_access(self.employee, ["PhoneXpert Accessories UK"])
		allowed = permitted_branches({"name": self.employee, "branch": "PhoneXpert Sales UK"})
		self.assertIn("PhoneXpert Accessories UK", allowed)
		self.assertIn("PhoneXpert Sales UK", allowed, "it keeps its own till")

	def test_a_name_that_is_not_a_branch_is_dropped_not_stored(self):
		"""A dead option in the dropdown is worse than none."""
		out = settings.save_till_access(self.employee, ["Nowhere At All"])
		self.assertEqual(out["granted"], [])
		self.assertIn("Nowhere At All", out["dropped"])

	def test_its_own_branch_is_not_an_other_till(self):
		out = settings.save_till_access(self.employee, ["PhoneXpert Sales UK"])
		self.assertEqual(out["granted"], [])

	def test_only_counter_logins_are_offered(self):
		"""A member of staff signs in as themselves and works where they are
		posted. It is the till — the keyboard on the counter — that sometimes
		has to be two counters at once, and listing twenty-seven people to
		find seven tills is what made this unreadable."""
		frappe.set_user("sreejithvenugopalsv@gmail.com")
		listed = {row["name"] for row in settings.till_access()["tills"]}
		self.assertTrue(listed, "no tills listed at all")
		for name in listed:
			self.assertTrue(
				frappe.db.get_value("Employee", name, "a3_is_counter_terminal"),
				f"{name} is a person, not a till")

		people = frappe.get_all("Employee",
		                        filters={"status": "Active", "user_id": ("is", "set"),
		                                 "a3_is_counter_terminal": 0},
		                        pluck="name")
		self.assertFalse(listed & set(people))

	def test_every_till_login_is_flagged_as_one(self):
		"""The flag is what Settings filters on, so a till that is missing it
		simply never appears and nobody can grant it anything."""
		unflagged = [row.user_id for row in frappe.get_all(
			"Employee",
			filters={"status": "Active", "user_id": ("like", "%@phonexpert.in"),
			         "a3_is_counter_terminal": 0},
			fields=["user_id"])]
		self.assertEqual(unflagged, [], f"till logins missing the flag: {unflagged}")

	def test_the_patch_flags_the_tills_it_makes(self):
		self.assertIn("a3_is_counter_terminal",
		              _src("patches", "vellarada_tills_can_sign_in.py"))

	def test_the_picker_is_tick_boxes_not_a_multi_select(self):
		"""`<select multiple>` asks the counter to know that ctrl-click adds
		and a plain click throws the rest away."""
		js = _src("public", "js", "a3_settings.js")
		block = js[js.index("function paintTillAccess()"):]
		block = block[:block.index("\n\tasync function saveAccess")]
		self.assertNotIn("multiple", block)
		self.assertIn('class="ta-pick', block)
		self.assertIn('type="checkbox"', block)

	def test_the_list_adds_to_the_same_shop_checkbox_rather_than_replacing_it(self):
		source = _src("api", "staff.py")
		self.assertIn("_counters_at_the_same_site(employee, home) + _granted_counters(employee)",
		              source)

	def test_no_duplicate_when_both_routes_offer_the_same_till(self):
		from a3_retail.api.staff import permitted_branches

		frappe.db.set_value("Employee", self.employee, "a3_can_switch_counter", 1,
		                    update_modified=False)
		self.addCleanup(frappe.db.set_value, "Employee", self.employee,
		                "a3_can_switch_counter", 0)
		settings.save_till_access(self.employee, ["PhoneXpert Accessories UK"], same_site=1)
		allowed = permitted_branches({"name": self.employee, "branch": "PhoneXpert Sales UK"})
		self.assertEqual(len(allowed), len(set(allowed)), allowed)


class TestTheVelleradaTillLogins(FrappeTestCase):
	def test_the_patch_runs_on_a_live_site(self):
		self.assertIn("a3_retail.patches.vellarada_tills_can_sign_in", _src("patches.txt"))

	def test_it_carries_no_password(self):
		"""A patch lives in the repository, and so would the password."""
		source = _src("patches", "vellarada_tills_can_sign_in.py")
		for word in ("new_password", "update_password", "PhoneXpert@"):
			self.assertNotIn(word, source, word)

	def test_each_till_is_a_website_user_not_a_desk_one(self):
		"""Inserting the Employee hands the account Frappe's own Employee
		role, which has desk access and would pull the till into the desk."""
		for login in ("slv@phonexpert.in", "acv@phonexpert.in", "svv@phonexpert.in"):
			if not frappe.db.exists("User", login):
				self.skipTest("the till patch has not run on this site")
			self.assertEqual(frappe.db.get_value("User", login, "user_type"),
			                 "Website User", login)
			roles = {r.role for r in frappe.get_doc("User", login).roles}
			self.assertNotIn("Employee", roles, login)
			self.assertIn("A3 Branch Staff", roles, login)

	def test_each_one_knows_which_counter_it_is(self):
		for code, branch in (("slv", "PhoneXpert Sales VLD"),
		                     ("acv", "PhoneXpert Accessories VLD"),
		                     ("svv", "PhoneXpert Services VLD")):
			row = frappe.db.get_value("Employee", {"user_id": f"{code}@phonexpert.in"},
			                          ["branch", "employee_name"], as_dict=True)
			if not row:
				self.skipTest("the till patch has not run on this site")
			self.assertEqual(row.branch, branch)
			self.assertEqual(row.employee_name, f"{code.upper()} Counter")
