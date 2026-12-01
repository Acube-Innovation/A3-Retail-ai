# Copyright (c) 2026, Acube Innovations Pvt Ltd and contributors
# For license information, please see license.txt
"""Is WhatsApp actually able to send? — one answer, with the reason.

Bringing the integration back up after the ban means several separate things
have to be true at once, and when a message silently fails to leave there is
nothing on screen to say which one is missing. The counter sees a bill that
"sent" and a customer who never got it; the only trace is a Message Log row
with an error code nobody is looking at.

So this walks the whole chain in order and reports every link, rather than
stopping at the first problem — when you are setting it up you want the whole
list, not one item at a time.

	bench --site <site> execute a3_retail.communication.preflight.report

Nothing here sends anything or changes anything. `test_send` does, and it is a
separate call you make on purpose.
"""

import frappe
from frappe.utils import cint

from a3_retail.setup.whatsapp_templates import TEMPLATES

PANEL_API = "https://wa-api.cloud/api/v1"


class Check:
	"""One link in the chain: did it pass, and what do I do if not."""

	def __init__(self, name: str, ok: bool, detail: str = "", fix: str = ""):
		self.name, self.ok, self.detail, self.fix = name, ok, detail, fix

	def as_dict(self) -> dict:
		return {"name": self.name, "ok": self.ok, "detail": self.detail, "fix": self.fix}


# ---------------------------------------------------------------------------
# The chain
# ---------------------------------------------------------------------------
def check() -> dict:
	"""Every condition a send depends on, in the order it depends on them."""
	checks: list[Check] = []
	settings = frappe.get_single("WhatsApp Settings")

	checks.append(_provider(settings))
	checks.append(_base_url(settings))
	checks.append(_token(settings))
	checks.append(_channel(settings))
	checks.extend(_templates())
	checks.append(_review_codes())
	checks.append(_enabled(settings))
	checks.append(_rules())

	blocking = [c for c in checks if not c.ok and c.name != "Communication rules"]
	return {
		"ready": not blocking,
		"checks": [c.as_dict() for c in checks],
		"blocking": [c.name for c in blocking],
	}


def _provider(settings) -> Check:
	name = settings.provider or ""
	return Check("Provider", name == "Libromi",
	             f"set to {name!r}",
	             "WhatsApp Settings → Provider → Libromi")


def _base_url(settings) -> Check:
	url = (settings.api_base_url or "").strip().rstrip("/")
	# The field ships Meta's own default. The provider falls back to the panel
	# API when it sees that, so this is not fatal — but a URL that says
	# facebook while the provider says Libromi is a trap for the next reader.
	ok = url == PANEL_API
	return Check("API base URL", ok, f"{url!r}" + ("" if ok else f" — the provider will use {PANEL_API}"),
	             f"WhatsApp Settings → API Base URL → {PANEL_API}")


def _token(settings) -> Check:
	token = settings.get_password("access_token", raise_exception=False)
	return Check("API token", bool(token),
	             f"set, {len(token)} characters" if token else "not set",
	             "Libromi panel → Settings → API Tokens, then paste it into "
	             "WhatsApp Settings → Access Token")


def _channel(settings) -> Check:
	"""Which WhatsApp number a message goes out from."""
	profiles = frappe.get_all(
		"WhatsApp Sender Profile",
		filters={"is_active": 1},
		fields=["name", "profile_name", "stream", "branch", "phone_number_id"])

	usable = [p for p in profiles if (p.phone_number_id or "").strip()]
	fallback = (settings.get("business_account_id") or "").strip()

	if usable:
		shown = ", ".join(f"{p.profile_name} → channel {p.phone_number_id}" for p in usable[:4])
		return Check("Sending number", True, f"{len(usable)} active: {shown}")
	if fallback:
		return Check("Sending number", True,
		             f"no sender profile; falling back to WABA ID {fallback}")
	return Check("Sending number", False,
	             f"{len(profiles)} active profiles, none with a channel id",
	             "Put the Libromi channel id in WhatsApp Sender Profile → "
	             "Phone Number ID (a profile with no branch is the default "
	             "for its stream)")


def _templates() -> list[Check]:
	"""Every message in the catalogue must exist here and be named the same
	thing on Libromi — the send names the template, so a mismatch is a
	rejection, not a fallback."""
	checks = []
	missing, unnamed, unapproved = [], [], []

	for spec in TEMPLATES:
		row = frappe.db.get_value("WhatsApp Template", {"template_key": spec["key"]},
		                          ["name", "meta_template_name", "approval_status",
		                           "is_active"], as_dict=True)
		if not row:
			missing.append(spec["key"])
			continue
		if not (row.meta_template_name or "").strip():
			unnamed.append(spec["key"])
		if row.approval_status != "Approved":
			unapproved.append(f"{spec['key']} ({row.approval_status})")

	checks.append(Check(
		"Templates present", not missing and not unnamed,
		f"{len(TEMPLATES) - len(missing)} of {len(TEMPLATES)} in place"
		+ (f"; missing {', '.join(missing)}" if missing else "")
		+ (f"; unnamed {', '.join(unnamed)}" if unnamed else ""),
		"bench --site <site> execute "
		"a3_retail.setup.whatsapp_templates.ensure_templates"))

	# Approval is Meta's answer, not ours, so this reports rather than fixes.
	# When nothing is installed there is nothing to have an opinion about, and
	# saying "all approved" about an empty set is the one answer that would
	# send someone off looking in the wrong place.
	if missing and not unapproved:
		checks.append(Check("Templates approved", False,
		                    "nothing installed yet to approve",
		                    "Seed them first, then come back to this line"))
	else:
		checks.append(Check(
			"Templates approved", not unapproved,
			"all approved" if not unapproved else f"not yet: {', '.join(unapproved)}",
			"Approve them in the Libromi panel, then set approval_status on each "
			"WhatsApp Template (or run preflight.mark_approved after a test send "
			"that lands)"))

	return checks


def _review_codes() -> Check:
	"""The review button's URL is per shop, and an empty one drops the button."""
	rows = frappe.get_all("Branch Profile", filters={"is_active": 1},
	                      fields=["branch", "site", "google_review_code"])
	shops = [r for r in rows if (r.site or "").upper() in ("PSLA", "UK")]
	missing = [r.branch for r in shops if not (r.google_review_code or "").strip()]
	return Check("Review links", not missing,
	             f"{len(shops) - len(missing)} of {len(shops)} shops"
	             + (f"; missing {', '.join(missing)}" if missing else ""),
	             "Branch Profile → Google Review Code")


def _enabled(settings) -> Check:
	return Check("Switched on", bool(settings.enabled),
	             "enabled" if settings.enabled else "disabled — nothing leaves, "
	             "messages park in the log as Queued",
	             "WhatsApp Settings → Enabled, once everything above passes")


def _rules() -> Check:
	"""Informational. The counter-driven sends — invoice, job card status —
	call `engine.notify` directly and do not need a rule. Rules are the
	scheduled layer on top (reminders, follow-ups)."""
	active = cint(frappe.db.get_single_value("A3 Retail Settings",
	                                         "activate_communication_rules"))
	count = frappe.db.count("Communication Rule", {"is_active": 1})
	return Check("Communication rules", True,
	             f"{'on' if active else 'off'}, {count} active rules — "
	             "counter-driven messages do not need these")


# ---------------------------------------------------------------------------
# What the payload will look like, without sending it
# ---------------------------------------------------------------------------
def payloads(branch: str | None = None) -> dict:
	"""Build what would be posted for each template. No network, no log row.

	Worth looking at before the first real send: it shows the template name
	Libromi will be asked for and the component tree it will get.
	"""
	from a3_retail.communication.providers.libromi import LibromiProvider

	provider = LibromiProvider()
	settings = frappe.get_single("WhatsApp Settings")
	out = {}

	for spec in TEMPLATES:
		name = frappe.db.get_value("WhatsApp Template", {"template_key": spec["key"]}, "name")
		if not name:
			out[spec["key"]] = {"error": "not installed"}
			continue

		log = frappe.new_doc("WhatsApp Message Log")
		log.template = name
		log.to_number = "9999999999"
		log.branch = branch
		log.payload = frappe.as_json({
			"params": {str(i): f"<{field}>" for i, (field, _, _)
			           in enumerate(spec["params"], start=1)}})
		out[spec["key"]] = provider.payload_for(log, settings)

	return out


# ---------------------------------------------------------------------------
# The one that actually sends
# ---------------------------------------------------------------------------
def test_send(mobile: str, template_key: str = "job_card_created") -> dict:
	"""Send one real message, to a number you own.

	This is the only check that proves the template name matches what Libromi
	has approved — there is no public endpoint on the panel API to list them,
	so a send is the test. It writes a Message Log row like any other send.
	"""
	from a3_retail.communication.engine import send_template

	spec = next((s for s in TEMPLATES if s["key"] == template_key), None)
	if not spec:
		frappe.throw(f"No template called {template_key}. "
		             f"Try one of: {', '.join(s['key'] for s in TEMPLATES)}")

	params = {str(i): f"Test {field}" for i, (field, _, _)
	          in enumerate(spec["params"], start=1)}
	sent = send_template(template_key, mobile, params, stream=spec.get("stream", "Service"))

	log = frappe.get_all("WhatsApp Message Log",
	                     filters={"to_number": ["like", f"%{mobile[-10:]}"]},
	                     fields=["name", "status", "error_code", "error_message",
	                             "provider_message_id"],
	                     order_by="creation desc", limit=1)
	return {"handed_off": bool(sent), "log": log[0] if log else None}


def mark_approved(keys: list[str] | None = None) -> list[str]:
	"""Record that Meta has approved these. Only after a send that landed."""
	done = []
	for spec in TEMPLATES:
		if keys and spec["key"] not in keys:
			continue
		name = frappe.db.get_value("WhatsApp Template", {"template_key": spec["key"]}, "name")
		if name:
			frappe.db.set_value("WhatsApp Template", name, "approval_status", "Approved")
			done.append(spec["key"])
	frappe.db.commit()
	return done


# ---------------------------------------------------------------------------
# For a terminal
# ---------------------------------------------------------------------------
def report():
	"""`bench --site <site> execute a3_retail.communication.preflight.report`"""
	result = check()
	print("\nWhatsApp — can a message leave?\n")
	for row in result["checks"]:
		print(f"  {'PASS' if row['ok'] else 'FAIL'}  {row['name']:22} {row['detail']}")
		if not row["ok"] and row["fix"]:
			print(f"        → {row['fix']}")

	print("\n  " + ("Ready to send." if result["ready"]
	                else "Not ready: " + ", ".join(result["blocking"])) + "\n")
	return result
