# Copyright (c) 2026, Acube Innovations Pvt Ltd and contributors
# For license information, please see license.txt
"""One bill-number prefix per kind of counter, on the branch itself.

Until now the prefix was a dictionary in `utils/mbb_series.py`, holding the
two mappings carried over from myBillBook. Everything else billed on
ERPNext's own `SINV-26-00498`, which says nothing about where the bill came
from, and a new counter needed a deploy to get a series at all.

The prefix now lives on `Branch Profile.invoice_prefix`, and this fills it in:

    PT  sales        Sales PSLA · Sales UK · Sales VLD
    PD  accessories  Accessories PSLA · Accessories UK · Accessories VLD
    SV  service      Services PSLA · Services UK · Services VLD

**Counters of the same kind share one running number**, which is the point.
`PT/SL/26-27/2065` is the shop's two-thousand-and-sixty-fifth sale whichever
till rang it, and two tills on separate sequences under one GSTIN would
sooner or later issue the same bill number twice — which is what `P/` was
already doing before any of this.

So accessories keeps **PD**, the series Udayankulangara carried over from
"Digital Store & Care", and Parassala and Vellarada join it rather than
starting a second accessories sequence. Service is new: nothing was ever
billed on myBillBook there, so `SV` starts at 1.

Distribution is left alone. Its myBillBook prefix was the bare `P/`, which
was already colliding with Accessories PSLA under one GSTIN, and carrying
that forward would carry the collision forward.

Safe to run again, and it never overwrites a prefix somebody has since set
by hand — the shop can change these in Settings now, and this must not undo
that on the next deploy.
"""

import frappe

from a3_retail.utils.mbb_series import FY

PREFIXES = {
	"PT": ["PhoneXpert Sales PSLA", "PhoneXpert Sales UK", "PhoneXpert Sales VLD"],
	"PD": ["PhoneXpert Accessories PSLA", "PhoneXpert Accessories UK",
	       "PhoneXpert Accessories VLD"],
	"SV": ["PhoneXpert Services PSLA", "PhoneXpert Services UK",
	       "PhoneXpert Services VLD"],
}

# What was already true before this patch, from the shipped mapping. A branch
# already on its prefix is not "set by hand" — it is where this patch would
# have put it — so filling the field for it is not an overwrite.
WAS_SHIPPED = {"PhoneXpert Sales PSLA": "PT", "PhoneXpert Sales UK": "PT",
               "PhoneXpert Accessories UK": "PD"}

# A service bill is a Sales Invoice, so SV needs the sale and the return.
NEW_CODES = ("SL", "SR")


def execute():
	if not frappe.db.has_column("Branch Profile", "invoice_prefix"):
		return

	set_now, kept, missing = [], [], []

	for prefix, branches in PREFIXES.items():
		for branch in branches:
			name = frappe.db.get_value("Branch Profile", {"branch": branch}, "name")
			if not name:
				missing.append(branch)
				continue

			current = (frappe.db.get_value("Branch Profile", name, "invoice_prefix")
			           or "").strip()
			if current and current != WAS_SHIPPED.get(branch):
				# Somebody chose this. Leave it.
				kept.append(f"{branch} on {current}")
				continue
			if current == prefix:
				continue

			frappe.db.set_value("Branch Profile", name, "invoice_prefix", prefix,
			                    update_modified=False)
			set_now.append(f"{branch} -> {prefix}")

	_offer_the_new_series()
	frappe.clear_cache(doctype="Branch Profile")
	frappe.db.commit()

	print(f"  {len(set_now)} counter(s) given a prefix")
	for line in set_now:
		print(f"      {line}")
	if kept:
		print(f"  left as the shop set them: {', '.join(kept)}")
	if missing:
		print(f"  no branch profile for: {', '.join(missing)}")


def _offer_the_new_series():
	"""Let the desk recognise `SV/…` as a naming series.

	The per-branch hook picks the series whatever the options say; this only
	stops the desk showing it as something unknown, and lets a bill be made
	there by hand.
	"""
	from frappe.custom.doctype.property_setter.property_setter import make_property_setter

	doctype = "Sales Invoice"
	wanted = [f"SV/{code}/{FY}/.#" for code in NEW_CODES]
	current = frappe.db.get_value(
		"Property Setter",
		{"doc_type": doctype, "field_name": "naming_series", "property": "options"},
		"value") or ""

	lines = [line for line in current.split("\n") if line.strip()]
	added = [series for series in wanted if series not in lines]
	if not added:
		return

	make_property_setter(doctype, "naming_series", "options",
	                     "\n".join(lines + added), "Text", validate_fields_for_doctype=False)
	print(f"  added to the naming-series list: {', '.join(added)}")
