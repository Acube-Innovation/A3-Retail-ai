# Copyright (c) 2026, Acube Innovations Pvt Ltd and contributors
# For license information, please see license.txt
"""Point the site at Libromi again, now that the number is unbanned.

The WABA ban stopped messaging, and the restore that followed came back with
the communication side empty — no templates, no sender profiles, the provider
still reading "Meta Cloud API" with Meta's own graph URL underneath. Nothing
had been sent since; the three rows left in the log from 22 October are still
Queued, which is what `dispatch.deliver` does when the integration is off.

This puts back everything that lives in the app. What it deliberately does
not do:

- **It does not switch messaging on.** `enabled` stays as it finds it. The API
  token is a secret that belongs to the client's Libromi account and cannot
  come from a patch, and enabling a send path with no token behind it turns
  every bill into a Failed log row.
- **It does not mark any template Approved.** That is Meta's answer about the
  wording, and claiming it here would hide a rejection until a customer did
  not get their invoice.
- **It does not create the sender profiles.** `phone_number_id` — the Libromi
  channel — is mandatory on that doctype, which is the doctype saying that a
  profile without a channel is not a profile. Seeding blank ones past that
  rule would leave two records that cannot be saved without the very fact
  nobody has yet.

`a3_retail.communication.preflight.report` says what is still missing.
"""

import frappe

PANEL_API = "https://wa-api.cloud/api/v1"
METAS_OWN = "graph.facebook.com"


def execute():
	if not frappe.db.exists("DocType", "WhatsApp Settings"):
		return

	_point_at_libromi()
	_seed_templates()
	_sane_quiet_hours()
	frappe.db.commit()


def _point_at_libromi():
	settings = frappe.get_single("WhatsApp Settings")

	if settings.provider != "Libromi":
		settings.provider = "Libromi"

	# The field shipped with Meta's default. The provider already falls back to
	# the panel API when it sees that, but leaving `graph.facebook.com` sitting
	# under a Libromi provider is a trap for whoever reads this next.
	url = (settings.api_base_url or "").strip()
	if not url or METAS_OWN in url:
		settings.api_base_url = PANEL_API

	if not (settings.default_country_code or "").strip():
		settings.default_country_code = "91"

	settings.flags.ignore_permissions = True
	settings.save(ignore_permissions=True)


def _seed_templates():
	"""The catalogue is part of the app. It is seeded on every migrate now, so
	this is belt and braces for a site that has not migrated since."""
	from a3_retail.setup.whatsapp_templates import ensure_templates

	ensure_templates()


def _sane_quiet_hours():
	"""The single was seeded with a timestamp fragment rather than a time.

	`17:51:41.758411` to `17:51:41.758462` is a window fifty microseconds wide,
	which is not what anyone meant. Only Marketing templates are gated by it
	and every template the shop sends is Utility, so nothing is being held
	today — but the next Marketing template would inherit the nonsense.
	"""
	settings = frappe.get_single("WhatsApp Settings")
	start = str(settings.quiet_hours_from or "")
	stop = str(settings.quiet_hours_to or "")

	# A real setting is a round-ish time; a seeded accident carries microseconds
	# and matches its own end to the second.
	looks_seeded = ("." in start and "." in stop and start[:8] == stop[:8])
	if not start or not stop or looks_seeded:
		settings.quiet_hours_from = "21:00:00"
		settings.quiet_hours_to = "09:00:00"
		settings.flags.ignore_permissions = True
		settings.save(ignore_permissions=True)
