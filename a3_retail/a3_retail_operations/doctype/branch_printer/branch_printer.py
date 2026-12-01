# Copyright (c) 2026, Acube Innovations Pvt Ltd and contributors
# For license information, please see license.txt
"""A printer a branch can send something to.

One row per physical printer, so a shop with a thermal roll on the counter and
a sticker printer beside it has two, and the screen can say which is which.

The `queue` is the name the till's own print system knows it by. That name
comes from the till, not from here: the Settings screen asks the till's print
helper what is plugged in and offers the list, because a name typed from
memory is the single easiest way to make printing fail silently.
"""

import frappe
from frappe import _
from frappe.model.document import Document


class BranchPrinter(Document):
	def validate(self):
		self.queue = (self.queue or "").strip()
		self.printer_label = (self.printer_label or "").strip()
		self.copies = max(1, min(10, int(self.copies or 1)))
		self._one_default_for_each_kind()
		self._raw_is_for_labels()

	def _one_default_for_each_kind(self):
		"""Two defaults for one kind would make the choice a coin toss."""
		if not self.is_default:
			return
		others = frappe.get_all(
			"Branch Printer",
			filters={"branch": self.branch, "printer_type": self.printer_type,
			         "is_default": 1, "name": ("!=", self.name)},
			pluck="name")
		for other in others:
			frappe.db.set_value("Branch Printer", other, "is_default", 0)

	def _raw_is_for_labels(self):
		"""Raw means ZPL, and only the label printer understands it.

		Sent to a thermal roll or an A4 tray it prints the codes as text —
		pages of `^XA^FO50,50` — which wastes a roll before anyone notices.
		"""
		if self.send_raw and self.printer_type != "Label":
			frappe.throw(
				_("Only a label printer understands its own language. "
				  "Untick that for a {0} printer.").format((self.printer_type or "").lower()),
				title=_("Not for this printer"))
