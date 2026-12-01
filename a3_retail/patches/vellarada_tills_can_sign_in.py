# Copyright (c) 2026, Acube Innovations Pvt Ltd and contributors
# For license information, please see license.txt
"""Give the three Vellarada counters a login each.

`vellarada_branch_opens` made the branches; this makes the accounts that work
them. One shared login per counter, exactly as Parassala and Udayankulangara
have: the till signs in, and who gets credit for a sale is picked from "Sold
by" on the bill rather than by who is holding the keyboard.

Each login is an Employee with a User behind it, because the branch app reads
the counter's branch off the employee record — a User on its own has no branch
and the app would have nowhere to put it.

**No password is set here, deliberately.** A patch lives in the repository and
a password in the repository is a password everybody has. The accounts are
created able to sign in but without one; set them with

    bench --site <site> execute \\
        a3_retail.setup.staff_portal.provision --kwargs '{"branch": "..."}'

or from the desk, and write them down wherever the shop keeps the others.

Safe to run again: anything already on file is left exactly as it is.
"""

import frappe

from a3_retail.setup.staff_portal import PORTAL_ROLE, _convert

TILLS = [
	{"code": "SLV", "branch": "PhoneXpert Sales VLD", "roles": ["Sales Executive"]},
	{"code": "ACV", "branch": "PhoneXpert Accessories VLD", "roles": ["Sales Executive"]},
	{"code": "SVV", "branch": "PhoneXpert Services VLD", "roles": ["Service Manager"]},
]

DOMAIN = "phonexpert.in"


def execute():
	company = frappe.db.get_single_value("Global Defaults", "default_company")
	if not company:
		return

	made, already, waiting = [], [], []

	for spec in TILLS:
		if not frappe.db.exists("Branch", spec["branch"]):
			# The branch patch has not run, or did not get this far. Making a
			# counter for a shop that does not exist would leave an employee
			# nobody can place.
			waiting.append(spec["branch"])
			continue

		login = f"{spec['code'].lower()}@{DOMAIN}"
		if frappe.db.exists("Employee", {"user_id": login}):
			already.append(login)
			continue

		_user(login, spec)
		_employee(login, spec, company)
		# Inserting the Employee hands the account Frappe's own "Employee"
		# role, which has desk access — and one desk role turns the user back
		# into a System User, so the till could reach the desk instead of the
		# branch app. `_convert` is the same step `provision` uses: it strips
		# those roles and asserts Website User afterwards.
		_convert(login, None)
		made.append(login)

	frappe.db.commit()

	print(f"  Vellarada: {len(made)} till login(s) created")
	for login in made:
		print(f"      {login}")
	if already:
		print(f"  already on file, left alone: {', '.join(already)}")
	if waiting:
		print(f"  !! no branch yet for: {', '.join(waiting)} — run "
		      "a3_retail.patches.vellarada_branch_opens first")
	if made:
		print("  no passwords were set — a patch is in the repository, and so "
		      "would the password be. Set them before the shop opens.")


def _user(login: str, spec: dict):
	if frappe.db.exists("User", login):
		return

	doc = frappe.new_doc("User")
	doc.email = login
	doc.first_name = spec["code"]
	doc.last_name = "Counter"
	doc.send_welcome_email = 0
	doc.enabled = 1
	for role in spec["roles"] + [PORTAL_ROLE]:
		if frappe.db.exists("Role", role):
			doc.append("roles", {"role": role})
	doc.flags.ignore_permissions = True
	doc.insert(ignore_permissions=True)

	# The branch app is the only way in for a counter, so the account must be
	# a Website User. `set_system_user()` derives that from role desk access on
	# save, and a stray desk role silently undoes it — so it is asserted.
	if frappe.db.get_value("User", login, "user_type") != "Website User":
		frappe.db.set_value("User", login, "user_type", "Website User",
		                    update_modified=False)


def _employee(login: str, spec: dict, company: str):
	like = frappe.db.get_value(
		"Employee", {"user_id": f"{_sibling(spec['code'])}@{DOMAIN}"},
		["date_of_joining", "gender", "date_of_birth", "holiday_list"], as_dict=True)

	doc = frappe.new_doc("Employee")
	# Frappe builds `employee_name` from the name parts and overwrites whatever
	# is set directly, so the "Counter" has to be the surname.
	doc.first_name = spec["code"]
	doc.last_name = "Counter"
	doc.user_id = login
	doc.branch = spec["branch"]
	doc.company = company
	doc.status = "Active"
	# A till is not a person. These are what the doctype insists on, filled the
	# way the other counters already are rather than invented afresh.
	doc.gender = (like or {}).get("gender") or "Prefer not to say"
	doc.date_of_birth = (like or {}).get("date_of_birth") or "2000-01-01"
	doc.date_of_joining = (like or {}).get("date_of_joining") or frappe.utils.nowdate()
	if (like or {}).get("holiday_list"):
		doc.holiday_list = like["holiday_list"]
	# A shared counter login, not a member of staff. The flag keeps it out of
	# the salesman list and off incentives, and it is what Settings filters on
	# to show tills rather than people.
	if doc.meta.has_field("a3_is_counter_terminal"):
		doc.a3_is_counter_terminal = 1
	doc.flags.ignore_permissions = True
	doc.insert(ignore_permissions=True)


def _sibling(code: str) -> str:
	"""The Udayankulangara counter of the same kind, to copy the dull fields
	off. SLV -> SLU, ACV -> ACU, SVV -> SVU."""
	return code[:2].lower() + "u"
