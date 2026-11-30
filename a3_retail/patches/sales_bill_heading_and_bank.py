# Copyright (c) 2026, Acube Innovations Pvt Ltd and contributors
# For license information, please see license.txt
"""The heading and the bank account every sales branch's bill carries.

The sales counters are one business to their customers — "PhoneXpert The
Digital store" — whichever of the two shops rang the bill up, and its bills
have always closed with the account a customer paying by transfer is sent to.
Sales PSLA already carried the heading; Sales UK did not, and no branch had
anywhere to keep the bank details at all (the fields arrive with this patch's
own migration).

The address under the heading stays each branch's own, read from its Branch
Profile. Nothing a branch already has on file is overwritten.
"""

import frappe

HEADING = "PhoneXpert The Digital store"
SALES_BRANCHES = ("PhoneXpert Sales PSLA", "PhoneXpert Sales UK")

# As printed on the shop's bills to date.
BANK = {
	"bank_holder_name": "Sreejith V",
	"bank_ifsc": "FDRL0001027",
	"bank_account_no": "99980102696569",
	"bank_name": "Federal Bank, PARASSALA",
}


def execute():
	changed = []
	for branch in SALES_BRANCHES:
		name = frappe.db.get_value("Branch Profile", {"branch": branch}, "name")
		if not name:
			continue
		values = {}
		if not frappe.db.get_value("Branch Profile", name, "trade_name"):
			values["trade_name"] = HEADING
		for field, value in BANK.items():
			if frappe.db.has_column("Branch Profile", field) \
					and not frappe.db.get_value("Branch Profile", name, field):
				values[field] = value
		if values:
			frappe.db.set_value("Branch Profile", name, values, update_modified=False)
			changed.append(f"{branch}: {', '.join(values)}")
	frappe.db.commit()
	for line in changed:
		print("  " + line)
	missing = [branch for branch in SALES_BRANCHES
	           if not frappe.db.get_value("Branch Profile", {"branch": branch}, "address")]
	if missing:
		print("  no address on file, so the bill prints the heading alone: " + ", ".join(missing))
