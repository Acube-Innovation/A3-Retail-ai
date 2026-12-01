# Copyright (c) 2026, Acube Innovations Pvt Ltd and contributors
# For license information, please see license.txt
"""Bringing WhatsApp back up on Libromi after the ban.

The failure these guard against is a quiet one. Every link in the chain —
provider, token, channel, template name — fails the same way when it is
missing: the message does not arrive and the counter is told it sent. So the
tests are mostly about the chain being *checkable*, and about the catalogue
being seeded by the app rather than assembled by hand on each site, which is
what left the restored site with no templates at all.
"""

import frappe
from frappe.tests.utils import FrappeTestCase

from a3_retail.communication import preflight
from a3_retail.setup.whatsapp_templates import TEMPLATES, ensure_templates


def _source(*parts: str) -> str:
	return open(frappe.get_app_path("a3_retail", *parts), encoding="utf-8").read()


class TestTheCatalogueIsPartOfTheApp(FrappeTestCase):
	def test_a_migrate_puts_the_templates_back(self):
		"""The restored site came back with none, because nothing seeded them.

		`ensure_templates` existed and was tested; it was simply never called
		outside a test, so every site was one restore away from silence."""
		source = _source("setup", "install_defaults.py")
		self.assertIn("whatsapp_templates", source)
		self.assertIn("whatsapp_templates.ensure_templates()", source)

	def test_seeding_is_safe_to_repeat(self):
		ensure_templates()
		again = ensure_templates()
		self.assertEqual(again["created"], [])

	def test_every_message_the_code_asks_for_is_defined(self):
		"""A template key named in code with nothing behind it fails at the
		provider with `no_template_name`, after the customer was told it went."""
		from a3_retail.api.service_pos import TEMPLATE_BY_STATUS

		defined = {spec["key"] for spec in TEMPLATES}
		self.assertEqual(set(TEMPLATE_BY_STATUS.values()) - defined, set())
		for key in ("sale_invoice", "portal_otp"):
			self.assertIn(key, defined, f"{key} is sent by code but not defined")

	def test_the_login_code_has_a_template_at_last(self):
		"""`send_otp` has named `portal_otp` since the portal was written, and
		nothing defined it — so every OTP failed."""
		spec = next(s for s in TEMPLATES if s["key"] == "portal_otp")
		self.assertEqual(spec["category"], "Authentication")
		self.assertEqual(len(spec["params"]), 1,
		                 "Meta's Authentication templates take the code alone")

	def test_the_otp_send_passes_only_the_code(self):
		"""A second variable against a one-variable template is rejected
		outright, so `purpose` must not reach the message."""
		source = _source("communication", "engine.py")
		block = source[source.index("def send_otp("):]
		# To the next top-level def, not the next blank line — the blank line
		# is inside the docstring.
		end = block.find("\ndef ", 1)
		block = block[:end] if end > 0 else block
		self.assertIn('{"1": otp}', block)
		self.assertNotIn('"2": purpose', block)

	def test_everything_else_stays_transactional(self):
		"""Marketing is gated by opt-in, quiet hours and a daily cap. A bill
		must never land in that category."""
		for spec in TEMPLATES:
			expected = "Authentication" if spec["key"] == "portal_otp" else "Utility"
			self.assertEqual(spec.get("category", "Utility"), expected,
			                 f"{spec['key']} is in the wrong category")

	def test_the_seeder_honours_the_category_it_is_given(self):
		ensure_templates()
		self.assertEqual(
			frappe.db.get_value("WhatsApp Template", {"template_key": "portal_otp"},
			                    "category"), "Authentication")
		self.assertEqual(
			frappe.db.get_value("WhatsApp Template", {"template_key": "sale_invoice"},
			                    "category"), "Utility")

	def test_approval_is_never_assumed(self):
		"""Meta decides. A patch that marked these Approved would hide a
		rejection until a customer did not get their invoice."""
		# Mentioning it is fine — both files explain why they leave it alone.
		# Writing it is not.
		for module in (("patches", "whatsapp_back_after_the_ban.py"),
		               ("setup", "whatsapp_templates.py")):
			source = _source(*module)
			self.assertNotIn("doc.approval_status", source)
			# `set_value(..., "approval_status", "Approved")` is the other way
			# it could be written, and it carries the field name with a comma.
			self.assertNotIn('"approval_status",', source)


class TestThePreflightAnswersTheQuestion(FrappeTestCase):
	def setUp(self):
		ensure_templates()

	def test_it_reports_every_link_rather_than_the_first_broken_one(self):
		result = preflight.check()
		names = [c["name"] for c in result["checks"]]
		for wanted in ("Provider", "API token", "Sending number",
		               "Templates present", "Switched on"):
			self.assertIn(wanted, names)

	def test_a_missing_token_is_blocking_and_says_where_to_get_one(self):
		was = frappe.db.get_single_value("WhatsApp Settings", "provider")
		self.addCleanup(frappe.db.set_single_value, "WhatsApp Settings", "provider", was)

		result = preflight.check()
		token = next(c for c in result["checks"] if c["name"] == "API token")
		if not token["ok"]:
			self.assertIn("API Tokens", token["fix"])
			self.assertIn("API token", result["blocking"])

	def test_an_empty_catalogue_is_never_reported_as_approved(self):
		"""Saying "all approved" about nothing at all is the one answer that
		sends someone looking in the wrong place."""
		rows = [frappe.db.get_value("WhatsApp Template", {"template_key": s["key"]}, "name")
		        for s in TEMPLATES]
		for name in filter(None, rows):
			frappe.db.set_value("WhatsApp Template", name, "template_key",
			                    f"parked-{name}", update_modified=False)
		self.addCleanup(ensure_templates)
		self.addCleanup(frappe.db.rollback)

		approved = next(c for c in preflight.check()["checks"]
		                if c["name"] == "Templates approved")
		self.assertFalse(approved["ok"])
		self.assertIn("nothing installed", approved["detail"])

	def test_rules_being_off_does_not_block_a_bill(self):
		"""The counter's own sends call `engine.notify` directly; rules are the
		scheduled layer on top."""
		result = preflight.check()
		self.assertNotIn("Communication rules", result["blocking"])

	def test_it_sends_nothing(self):
		source = _source("communication", "preflight.py")
		head = source[:source.index("def test_send(")]
		self.assertNotIn("requests.post", head)
		self.assertNotIn(".send(", head)

	def test_the_payload_names_the_template_libromi_must_know(self):
		"""There is no endpoint on the panel API to list approved names, so
		this is the last look before a real send."""
		built = preflight.payloads()
		for spec in TEMPLATES:
			body = built[spec["key"]]
			self.assertNotIn("error", body, f"{spec['key']} did not build")
			self.assertEqual(body["template"]["name"], spec["meta_name"])
			self.assertEqual(body["type"], "template")

	def test_the_invoice_still_carries_its_document(self):
		built = preflight.payloads()
		kinds = [c["type"] for c in built["sale_invoice"]["template"]["components"]]
		self.assertIn("body", kinds)

	def test_a_number_is_internationalised(self):
		built = preflight.payloads()
		self.assertTrue(built["job_card_created"]["to"].startswith("+91"))


class TestThePatch(FrappeTestCase):
	def test_it_runs_on_a_live_site(self):
		self.assertIn("a3_retail.patches.whatsapp_back_after_the_ban",
		              _source("patches.txt"))

	def test_it_does_not_switch_messaging_on(self):
		"""Enabling a send path with no token behind it turns every bill into
		a Failed log row."""
		source = _source("patches", "whatsapp_back_after_the_ban.py")
		self.assertNotIn('"enabled"', source)
		self.assertNotIn("settings.enabled =", source)

	def test_it_carries_no_secret(self):
		source = _source("patches", "whatsapp_back_after_the_ban.py")
		for word in ("access_token", "Bearer", "token ="):
			self.assertNotIn(word, source,
			                 "a credential has no business in the repository")

	def test_it_does_not_forge_a_sender_profile(self):
		"""`phone_number_id` is mandatory on that doctype — the doctype saying
		a profile without a channel is not a profile. The patch leaves it to
		the person who has the channel id, and preflight names it."""
		source = _source("patches", "whatsapp_back_after_the_ban.py")
		self.assertNotIn("WhatsApp Sender Profile", source.split('"""', 2)[-1])
		self.assertIn("Sending number",
		              _source("communication", "preflight.py"))
