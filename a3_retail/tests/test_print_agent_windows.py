# Copyright (c) 2026, Acube Innovations Pvt Ltd and contributors
# For license information, please see license.txt
"""The print agent on Windows — three printers, none of them the default.

This bench is Linux, so the spooler calls themselves cannot be exercised
here. What can be, and is, is everything around them: that the right backend
is chosen, that a label and a slip take the RAW path which is the one that
must not be "rendered", that an A4 bill without a PDF renderer is refused
rather than quietly sent somewhere else, and that the Linux path is
unchanged by any of it.

The spooler calls are marked plainly in the report as untested rather than
claimed.
"""

import importlib.util
import sys
from unittest import mock

import frappe
from frappe.tests.utils import FrappeTestCase


def _agent():
	"""Load the agent as a module. It is shipped to tills as a single file
	and deliberately imports nothing from the app."""
	path = frappe.get_app_path("a3_retail", "public", "print_agent",
	                           "a3_print_agent.py")
	spec = importlib.util.spec_from_file_location("a3_print_agent_undertest", path)
	module = importlib.util.module_from_spec(spec)
	spec.loader.exec_module(module)
	return module


def _src() -> str:
	return open(frappe.get_app_path("a3_retail", "public", "print_agent",
	                                "a3_print_agent.py"), encoding="utf-8").read()


class TestItStillNeedsNothingInstalled(FrappeTestCase):
	def test_it_imports_on_its_own(self):
		"""A till runs this with the Python that is already there."""
		agent = _agent()
		self.assertTrue(agent.VERSION)

	def test_nothing_outside_the_standard_library(self):
		source = _src()
		imports = [line.strip() for line in source.splitlines()
		           if line.startswith(("import ", "from ")) and "__future__" not in line]
		for line in imports:
			name = line.split()[1].split(".")[0]
			self.assertIn(name, sys.stdlib_module_names, line)

	def test_ping_does_not_use_a_unix_only_call(self):
		"""`os.uname` does not exist on Windows, and /ping is the first thing
		the screen calls — it would have thrown before anything printed."""
		# Code lines only; the comment beside the fix names the call it
		# replaced, and that is the point of the comment.
		code = [l for l in _src().splitlines()
		        if "#" not in l.split('"')[0] and not l.strip().startswith("#")]
		self.assertNotIn("os.uname", "\n".join(code))
		self.assertIn("platform.node()", _src())

	def test_pywin32_is_not_among_them(self):
		"""`win32print` would be the obvious way and it is a pip install —
		which is a thing somebody has to maintain on ten tills."""
		source = _src()
		# The import lines only — the file is allowed to *mention* pywin32
		# in explaining why it does not use it.
		imports = [l for l in source.splitlines() if l.startswith(("import ", "from "))]
		for line in imports:
			self.assertNotIn("win32", line, line)
		self.assertIn("ctypes.WinDLL", source, "the spooler is called through ctypes")


class TestTheRightBackendIsChosen(FrappeTestCase):
	def setUp(self):
		self.agent = _agent()

	def test_this_bench_is_on_the_cups_path(self):
		self.assertFalse(self.agent.WIN)

	def test_windows_routes_a_label_to_the_raw_path(self):
		"""ZPL is the printer's own language. Anything that renders it
		produces a page of text where a barcode should be."""
		agent = self.agent
		with mock.patch.object(agent, "WIN", True), \
		     mock.patch.object(agent, "printers",
		                       return_value=[{"queue": "LP46", "state": "idle",
		                                      "detail": "ready"}]), \
		     mock.patch.object(agent, "_win_send_raw", return_value="LP46-7") as raw, \
		     mock.patch.object(agent, "_win_send_doc") as doc:
			out = agent.send("LP46", b"^XA^FO50,50^FDtest^FS^XZ", "raw", "label", 1)
		self.assertEqual(out, "LP46-7")
		raw.assert_called_once()
		doc.assert_not_called()

	def test_windows_routes_an_a4_bill_to_the_pdf_path(self):
		agent = self.agent
		with mock.patch.object(agent, "WIN", True), \
		     mock.patch.object(agent, "printers",
		                       return_value=[{"queue": "HP", "state": "idle",
		                                      "detail": "ready"}]), \
		     mock.patch.object(agent, "_win_send_raw") as raw, \
		     mock.patch.object(agent, "_win_send_doc", return_value="HP-x") as doc:
			agent.send("HP", b"%PDF-1.4 ...", "doc", "bill", 1)
		doc.assert_called_once()
		raw.assert_not_called()

	def test_linux_still_goes_to_cups_whatever_the_kind(self):
		agent = self.agent
		with mock.patch.object(agent, "printers",
		                       return_value=[{"queue": "RP", "state": "idle",
		                                      "detail": "ready"}]), \
		     mock.patch.object(agent, "_cups_send", return_value="RP-1") as cups:
			agent.send("RP", b"hello", "raw", "slip", 1)
			agent.send("RP", b"%PDF", "doc", "bill", 1)
		self.assertEqual(cups.call_count, 2)


class TestItRefusesRatherThanGuesses(FrappeTestCase):
	def setUp(self):
		self.agent = _agent()

	def test_a_stopped_printer_is_refused_on_either_platform(self):
		"""Queuing onto a stopped printer looks like success and is not:
		the jobs pile up and all print at once when somebody starts it."""
		agent = self.agent
		for windows in (False, True):
			with mock.patch.object(agent, "WIN", windows), \
			     mock.patch.object(agent, "printers",
			                       return_value=[{"queue": "LP46", "state": "disabled",
			                                      "detail": "out of paper"}]):
				with self.assertRaises(agent.PrinterStopped):
					agent.send("LP46", b"^XA^XZ", "raw", "label", 1)

	def test_a_printer_that_is_not_there_is_refused(self):
		agent = self.agent
		with mock.patch.object(agent, "printers", return_value=[]):
			with self.assertRaises(LookupError):
				agent.send("Nowhere", b"x", "raw", "t", 1)

	def test_plain_text_needs_nothing_extra(self):
		"""The spooler has always rendered text through the driver. An A4
		bill sent as text prints on any printer Windows can see, with no
		second program on the till."""
		agent = self.agent
		with mock.patch.object(agent, "_sumatra", return_value=None), \
		     mock.patch.object(agent, "_win_send_typed", return_value="HP-9") as typed:
			out = agent._win_send_doc("HP", b"PhoneXpert\nInvoice PT/SL/26-27/2242\n",
			                          "bill", 1)
		self.assertEqual(out, "HP-9")
		self.assertEqual(typed.call_args[0][4], "TEXT")

	def test_a_label_still_goes_raw_not_text(self):
		"""Letting the driver lay out ZPL would print the codes instead of
		drawing the barcode."""
		agent = self.agent
		with mock.patch.object(agent, "_win_send_typed", return_value="LP-1") as typed:
			agent._win_send_raw("LP", b"^XA^FO50,50^FDx^FS^XZ", "label", 1)
		self.assertEqual(typed.call_args[0][4], "RAW")

	def test_only_a_pdf_still_needs_the_extra_file(self):
		agent = self.agent
		with mock.patch.object(agent, "_sumatra", return_value=None):
			with self.assertRaises(RuntimeError):
				agent._win_send_doc("HP", b"%PDF-1.4 x", "bill", 1)

	def test_a4_without_a_renderer_is_refused_not_redirected(self):
		"""Windows cannot send a PDF to a *named* printer on its own. The
		wrong answer is to let it go to the default — that is how a bill
		ends up on the sticker roll."""
		agent = self.agent
		with mock.patch.object(agent, "_sumatra", return_value=None):
			with self.assertRaises(RuntimeError) as caught:
				agent._win_send_doc("HP", b"%PDF-1.4 x", "bill", 1)
		said = str(caught.exception)
		self.assertIn("SumatraPDF", said)

	def test_the_counter_is_told_how_to_fix_it(self):
		"""An error a shop cannot act on is an error nobody reports."""
		agent = self.agent
		with mock.patch.object(agent, "_sumatra", return_value=None):
			try:
				agent._win_send_doc("HP", b"%PDF-1.4 x", "bill", 1)
			except RuntimeError as exc:
				self.assertIn("no installer", str(exc))


class TestTheScreenSide(FrappeTestCase):
	"""What the browser does with three printers and no dialogue."""

	def _js(self, name):
		return open(frappe.get_app_path("a3_retail", "public", "js", name),
		            encoding="utf-8").read()

	def test_every_print_tries_the_agent_before_the_dialogue(self):
		block = self._js("a3_branch.js")
		start = block.index("function printDoc(options)")
		block = block[start:start + 400]
		self.assertIn("silentPrint(parts)", block)

	def test_the_sticker_prints_itself_when_the_till_can(self):
		js = self._js("a3_service.js")
		block = js[js.index("async function showLabel(url)"):]
		block = block[:block.index("\n\t/**")]
		self.assertIn('A3.printerFor("Label")', block)
		self.assertIn("A3.printDoc(url)", block)

	def test_it_never_fires_at_the_windows_default_by_accident(self):
		"""`canPrintSilently` says yes when the till's *default* is that kind.
		For a job nobody clicked, that is not good enough — it has to be a
		real label printer, or the sticker roll gets a bill."""
		js = self._js("a3_service.js")
		block = js[js.index("async function showLabel(url)"):]
		block = block[:block.index("\n\t/**")]
		self.assertNotIn("canPrintSilently", block)

	def test_the_other_two_stay_one_click_each(self):
		html = open(frappe.get_app_path("a3_retail", "www", "retail", "service.html"),
		            encoding="utf-8").read()
		for button in ("done-print", "done-thermal", "done-label"):
			self.assertIn(button, html, button)
