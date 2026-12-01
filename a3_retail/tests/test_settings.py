# Copyright (c) 2026, Acube Innovations Pvt Ltd and contributors
# For license information, please see license.txt
"""The branch's own settings screen — printers, and what goes on the bill.

Two things here are worth more than the rest. A counter must not be able to
reach past the nine presentation fields the screen owns into the warehouses
and cost centres that sit beside them on Branch Profile. And a till with no
print helper must behave exactly as it did before, because six of the seven
branches will be in that state on the day this ships.
"""

import frappe
from frappe.tests.utils import FrappeTestCase

from a3_retail.api import settings as S

PREFIX = "A3-TEST-PRINTER"


def _source(*parts: str) -> str:
	return open(frappe.get_app_path("a3_retail", *parts), encoding="utf-8").read()


def _agent_source() -> str:
	# It lives under public/ so the site serves it: a till installs the helper
	# by fetching it from the same address the branch app is on.
	return _source("public", "print_agent", "a3_print_agent.py")


def _a_branch() -> str:
	return frappe.db.get_value("Branch Profile", {"is_active": 1}, "branch") \
		or frappe.db.get_value("Branch", {}, "name")


def _a_till() -> str | None:
	"""A real branch login, since that is the only thing that uses this screen."""
	rows = frappe.db.sql("""
		select u.name from `tabUser` u
		join `tabHas Role` r on r.parent = u.name
		join `tabEmployee` e on e.user_id = u.name
		where r.role = 'A3 Branch Staff' and u.enabled = 1
		  and ifnull(e.branch, '') != '' limit 1""", pluck=True)
	return rows[0] if rows else None


def _printer(branch, label, kind, queue, **extra):
	doc = frappe.new_doc("Branch Printer")
	doc.update({"branch": branch, "printer_label": f"{PREFIX} {label}",
	            "printer_type": kind, "queue": queue})
	doc.update(extra)
	doc.flags.ignore_permissions = True
	doc.insert(ignore_permissions=True)
	return doc


class TestOneDefaultForEachKind(FrappeTestCase):
	def test_a_second_default_stands_the_first_one_down(self):
		branch = _a_branch()
		first = _printer(branch, "roll one", "Thermal", "Q-ONE", is_default=1)
		second = _printer(branch, "roll two", "Thermal", "Q-TWO", is_default=1)

		self.assertEqual(
			frappe.db.get_value("Branch Printer", first.name, "is_default"), 0,
			"two defaults for one kind would make the choice a coin toss")
		self.assertEqual(
			frappe.db.get_value("Branch Printer", second.name, "is_default"), 1)

	def test_a_default_of_another_kind_is_untouched(self):
		branch = _a_branch()
		label = _printer(branch, "stickers", "Label", "Q-LABEL", is_default=1)
		_printer(branch, "roll", "Thermal", "Q-ROLL", is_default=1)

		self.assertEqual(
			frappe.db.get_value("Branch Printer", label.name, "is_default"), 1,
			"a thermal default says nothing about the label printer")


class TestTheLabelLanguageGuard(FrappeTestCase):
	def test_raw_is_refused_on_anything_but_a_label_printer(self):
		branch = _a_branch()
		with self.assertRaises(frappe.ValidationError):
			_printer(branch, "wrong", "Thermal", "Q-RAW", send_raw=1)

	def test_raw_is_allowed_on_a_label_printer(self):
		branch = _a_branch()
		doc = _printer(branch, "right", "Label", "Q-ZPL", send_raw=1)
		self.assertEqual(doc.send_raw, 1)


class TestWhatTheCounterMaySave(FrappeTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.till = _a_till()

	def setUp(self):
		if not self.till:
			self.skipTest("no branch login with an employee on this site")
		frappe.set_user(self.till)

	def tearDown(self):
		frappe.set_user("Administrator")

	def test_the_bill_fields_save(self):
		S.save_bill({"show_bill_time": 1, "serial_wording": "IMEI No",
		             "thermal_paper": "2 inch"})
		bill = S.overview()["bill"]
		self.assertEqual(bill["show_bill_time"], 1)
		self.assertEqual(bill["serial_wording"], "IMEI No")
		self.assertEqual(bill["thermal_paper"], "2 inch")

	def test_it_cannot_reach_the_warehouses_beside_them(self):
		branch = S.overview()["branch"]
		before = frappe.db.get_value("Branch Profile", {"branch": branch},
		                             "default_warehouse")

		S.save_bill({"show_bill_time": 1, "default_warehouse": "Stores - PT",
		             "cost_center": "Main - PT", "gstin": "11AAAAA0000A1Z5"})

		after = frappe.db.get_value("Branch Profile", {"branch": branch},
		                            "default_warehouse")
		self.assertEqual(before, after,
		                 "the screen owns nine presentation fields and nothing "
		                 "else on that profile")

	def test_a_paper_size_the_printer_cannot_take_is_refused(self):
		with self.assertRaises(frappe.ValidationError):
			S.save_bill({"thermal_paper": "A3"})

	def test_a_printer_needs_a_kind_and_a_queue(self):
		with self.assertRaises(frappe.ValidationError):
			S.save_printer({"printer_label": "No kind", "queue": "Q"})
		with self.assertRaises(frappe.ValidationError):
			S.save_printer({"printer_label": "No queue", "printer_type": "A4"})

	def test_another_branch_printer_is_refused(self):
		mine = S.overview()["branch"]
		other = frappe.db.get_value("Branch Profile",
		                            {"branch": ("!=", mine)}, "branch")
		if not other:
			self.skipTest("only one branch on this site")
		theirs = _printer(other, "not mine", "A4", "Q-THEIRS")
		with self.assertRaises(frappe.PermissionError):
			S.save_printer({"name": theirs.name, "printer_label": "stolen",
			                "printer_type": "A4", "queue": "Q-THEIRS"})

	def test_only_the_silent_printers_are_handed_to_the_screens(self):
		branch = S.overview()["branch"]
		_printer(branch, "silent", "Thermal", "Q-SILENT", direct_print=1, is_active=1)
		_printer(branch, "dialogue", "A4", "Q-DIALOGUE", direct_print=0, is_active=1)
		_printer(branch, "switched off", "Label", "Q-OFF", direct_print=1, is_active=0)

		queues = {p["queue"] for p in S.my_printers()["printers"]}
		self.assertIn("Q-SILENT", queues)
		self.assertNotIn("Q-DIALOGUE", queues,
		                 "a printer not set to skip the dialogue must not be "
		                 "printed to behind the counter's back")
		self.assertNotIn("Q-OFF", queues)


class TestATillWithNoHelperStillWorks(FrappeTestCase):
	"""Six of seven branches will be in this state on the day this ships."""

	def test_printing_falls_back_to_the_dialogue(self):
		"""A till with no helper and no kiosk setup must behave exactly as it
		always did: the dialogue opens and somebody picks the printer."""
		js = _source("public", "js", "a3_branch.js")
		block = js[js.index("\n\tfunction printDoc(options)"):]
		block = block[:block.index("\n\tfunction printViaDialog")]
		self.assertIn("if (done) return;", block)
		self.assertTrue(block.rstrip().endswith("printViaDialog(options);\n\t\t});\n\t}"),
		                "the last thing printDoc does, when nothing else "
		                "applied, is open the dialogue")

	def test_the_kiosk_answer_is_still_there_for_a_till_with_no_helper(self):
		"""Not every till will have the helper on day one. Chrome started
		with --kiosk-printing still prints to the machine's default without
		a dialogue, and that path needs no printer name — only what kind of
		thing the default is. It stays.
		"""
		js = _source("public", "js", "a3_settings.js")
		own = js[:js.index("// ----------------------------------------------- this till's printers")]
		self.assertIn("kiosk-kind", own)
		self.assertIn("kioskPrinting", own)
		self.assertNotIn("printer_label", own,
		                 "the kiosk half never needs a printer's name")

	def test_the_till_can_also_name_its_own_printers(self):
		"""With the helper running a *named* queue is the whole mechanism,
		and only this machine can see what is plugged into it. The counter
		used to have to telephone the owner to have them named."""
		js = _source("public", "js", "a3_settings.js")
		mine = js[js.index("// ----------------------------------------------- this till's printers"):]
		mine = mine[:mine.index("// --------------------------------------------------------------- admin")]
		self.assertIn("printer_label", mine)
		self.assertIn("mine-queue", mine)
		self.assertIn("auto_print", mine,
		              "several printers at once is the point of it")

	def test_the_owner_s_section_does_ask_for_the_name(self):
		js = _source("public", "js", "a3_settings.js")
		admin = js[js.index("// --------------------------------------------------------------- admin"):]
		self.assertIn("printer_label", admin)
		self.assertIn("pr-queue", admin)
		self.assertIn("direct_print", admin,
		              "which printers go without a dialogue is the point of it")

	def test_the_helper_is_never_waited_on_for_long(self):
		"""The settings screen asks the helper one thing — what printers this
		machine has, so the owner can assign them — and that ask is bounded
		like every other."""
		js = _source("public", "js", "a3_branch.js")
		block = js[js.index("async function agentPrinters()"):]
		block = block[:block.index("\n\t/**")]
		self.assertIn("AbortController", block)
		self.assertIn("stop.abort()", block)
		self.assertIn("AbortController", js)
		self.assertIn("stop.abort()", js,
		              "a till with no helper must not hang on every print")


class TestTheHelperIsNotReachableFromOutside(FrappeTestCase):
	def test_it_binds_this_machine_only(self):
		src = _agent_source()
		self.assertIn('default="127.0.0.1"', src,
		              "binding anything wider would put the shop's printers on "
		              "the network")

	def test_it_answers_only_the_sites_it_was_told_about(self):
		src = _agent_source()
		self.assertIn("self.origins", src)
		self.assertIn("this site may not use this printer", src)

	def test_a_queue_name_is_checked_before_it_reaches_the_shell(self):
		src = _agent_source()
		self.assertIn("QUEUE_OK", src)
		self.assertNotIn("shell=True", src,
		                 "a printer name must never be handed to a shell")

class TestGettingATillReadyWithoutTouchingIt(FrappeTestCase):
	"""The patch cannot reach a till, so it must leave nothing else undone here."""

	def test_it_fills_a_branch_that_has_no_answer(self):
		from a3_retail.patches import till_printing_ready as P

		profile = frappe.db.get_value("Branch Profile", {}, "name")
		frappe.db.set_value("Branch Profile", profile,
		                    {"serial_wording": "", "thermal_paper": ""},
		                    update_modified=False)
		frappe.clear_cache(doctype="Branch Profile")

		P.execute()

		got = frappe.db.get_value("Branch Profile", profile,
		                          ["serial_wording", "thermal_paper"], as_dict=True)
		self.assertEqual(got.serial_wording, "IMEI/Serial No",
		                 "an empty one prints a bill with no word above the IMEI")
		self.assertEqual(got.thermal_paper, "3 inch")

	def test_it_never_overwrites_a_branch_that_has_chosen(self):
		from a3_retail.patches import till_printing_ready as P

		profile = frappe.db.get_value("Branch Profile", {}, "name")
		frappe.db.set_value("Branch Profile", profile,
		                    {"serial_wording": "Device No", "thermal_paper": "2 inch"},
		                    update_modified=False)
		frappe.clear_cache(doctype="Branch Profile")

		P.execute()

		got = frappe.db.get_value("Branch Profile", profile,
		                          ["serial_wording", "thermal_paper"], as_dict=True)
		self.assertEqual(got.serial_wording, "Device No",
		                 "a branch that has chosen keeps its choice")
		self.assertEqual(got.thermal_paper, "2 inch")

	def test_it_is_registered_to_run(self):
		listed = open(frappe.get_app_path("a3_retail", "patches.txt"),
		              encoding="utf-8").read()
		self.assertIn("a3_retail.patches.till_printing_ready", listed)

	def test_a_tick_box_is_never_touched(self):
		"""Frappe stamps those as the column appears; a 0 later means "no"."""
		from a3_retail.patches import till_printing_ready as P

		self.assertNotIn("show_bill_time", P.WHEN_UNSET,
		                 "a tick box cannot be blank, so treating one as unset "
		                 "would overrule a branch that turned it off")
		for field in P.WHEN_UNSET:
			self.assertEqual(
				frappe.get_meta("Branch Profile").get_field(field).fieldtype
				in ("Data", "Select"), True,
				f"{field} must be a field that can genuinely be empty")



class TestATillCanFetchTheHelperFromTheSite(FrappeTestCase):
	"""One command per till, and the command needs somewhere to download from."""

	def test_the_helper_and_its_installer_are_served(self):
		import os
		for name in ("a3_print_agent.py", "install.sh", "README.md"):
			path = frappe.get_app_path("a3_retail", "public", "print_agent", name)
			self.assertTrue(os.path.exists(path),
			                f"{name} has to sit under public/ to be downloadable")

	def test_the_installer_checks_what_it_downloaded(self):
		src = _source("public", "print_agent", "install.sh")
		self.assertIn("ast.parse", src,
		              "a half-downloaded helper would start and then refuse every "
		              "job, which is worse than not starting")
		self.assertIn("--origin $SITE", src)


class TestShopsWithMoreThanOneTill(FrappeTestCase):
	"""A queue name only means something on the machine it is plugged into.

	Two counters in one shop both have a printer called EPSON-TM-T82 and they
	are different printers, so a record may name the till it belongs to.
	"""

	def test_a_printer_can_be_tied_to_one_till(self):
		branch = _a_branch()
		doc = _printer(branch, "front counter", "Thermal", "EPSON-TM-T82",
		               till="TILL-PSLA-1", direct_print=1)
		self.assertEqual(doc.till, "TILL-PSLA-1")

	def test_the_till_reaches_the_screens_that_print(self):
		branch = _a_branch()
		_printer(branch, "tied", "Thermal", "EPSON-TM-T82",
		         till="TILL-PSLA-2", direct_print=1, is_active=1)
		till = _a_till()
		if not till:
			self.skipTest("no branch login with an employee on this site")
		frappe.set_user(till)
		try:
			mine = S.overview()["branch"]
			if mine != branch:
				self.skipTest("the test printer is on another branch")
			rows = S.my_printers()["printers"]
			self.assertTrue(any(r.get("till") == "TILL-PSLA-2" for r in rows),
			                "the browser is the only thing that knows which "
			                "computer it is on, so it has to be told")
		finally:
			frappe.set_user("Administrator")

	def test_the_browser_only_prints_to_a_printer_meant_for_its_own_till(self):
		js = _source("public", "js", "a3_branch.js")
		self.assertIn("(!p.till || p.till === host)", js)
		self.assertIn("function thisTill", js)

	def test_a_missing_helper_is_not_waited_on_twice(self):
		"""Every route to the helper goes through printerFor, which refuses
		once the helper has already failed to answer. Without that, a till
		with printers configured but no helper would pause before every
		single bill — slower than the dialogue it replaced."""
		js = _source("public", "js", "a3_branch.js")
		self.assertIn("agentDown = true;", js, "a failure has to be remembered")
		block = js[js.index("async function printerFor(kind)"):]
		block = block[:block.index("\n\t/**")]
		self.assertIn("if (agentDown) return null;", block,
		              "the short-circuit belongs where every caller passes")

class TestNoTestCostsARoll(FrappeTestCase):
	"""A wrong driver turns one test print into a roll on the floor.

	It has happened twice on this project — CUPS auto-picked an HP Designjet
	PostScript driver, a 36-inch plotter, for a small thermal printer, and the
	printer fed paper until it ran out. So checking a printer must not need
	paper, and a job must never be left sitting on a stopped queue waiting to
	all print at once.
	"""

	def test_the_helper_can_be_asked_to_print_nothing(self):
		src = _agent_source()
		self.assertIn("dry_run", src)
		self.assertIn("def keep(", src,
		              "a dry run has to put the job somewhere a person can look")

	def test_the_helper_refuses_a_stopped_printer(self):
		src = _agent_source()
		self.assertIn("class PrinterStopped", src)
		self.assertIn("Nothing was queued.", src,
		              "queuing onto a stopped printer looks like success and is "
		              "not: the jobs all print at once when it restarts")


	def test_the_helper_has_a_mode_that_prints_nothing_at_all(self):
		src = _agent_source()
		self.assertIn("--no-paper", src)
		self.assertIn("no_paper", src)
		self.assertIn('if ask.get("dry_run") or self.no_paper:', src,
		              "in no-paper mode an ordinary print has to be caught too, "
		              "or trying the real screen still costs a roll")

class TestTheOneStepNobodyCanDoFromABrowser(FrappeTestCase):
	"""Chrome only prints without asking when it was started with the flag,
	and a web page cannot start Chrome. So the screen does the two things it
	can: it hands over the line that makes the shortcut, and it offers a way
	to find out whether the flag took."""

	def test_a_test_page_can_be_printed_before_anything_is_set_up(self):
		js = _source("public", "js", "a3_branch.js")
		self.assertIn("function printTestPage", js)
		self.assertIn("printTestPage,", js, "and it has to be exported")

	def test_the_test_page_costs_the_server_nothing(self):
		js = _source("public", "js", "a3_branch.js")
		block = js[js.index("function printTestPage"):]
		block = block[:block.index("\n\tfunction printDoc")]
		self.assertIn("srcdoc", block,
		              "built here, so it works before a printer or a document "
		              "exists")
		self.assertNotIn("download_pdf", block)

	def test_it_tells_the_person_what_each_outcome_means(self):
		js = _source("public", "js", "a3_branch.js")
		block = js[js.index("function printTestPage"):]
		block = block[:block.index("\n\tfunction printDoc")]
		self.assertIn("came out on its own", block)
		self.assertIn("kiosk-printing", block,
		              "a dialogue appearing is the diagnosis, so say so on the "
		              "paper where it will still be readable tomorrow")

	def test_the_shortcut_line_carries_the_flag_and_this_site(self):
		js = _source("public", "js", "a3_settings.js")
		self.assertIn("--kiosk-printing --app=", js)
		self.assertIn("window.location.origin", js,
		              "seven shops must not be asked to type the address")
		self.assertIn("CreateShortcut", js)

	def test_the_shortcut_is_offered_only_where_it_applies(self):
		js = _source("public", "js", "a3_settings.js")
		self.assertIn("onWindows()", js)
		self.assertIn("function onWindows", js)
