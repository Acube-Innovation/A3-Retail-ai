# Copyright (c) 2026, Acube Innovations Pvt Ltd and contributors
# For license information, please see license.txt
"""Get every branch ready to print, so only the printers are left to pick.

A patch runs on the server. The printers are plugged into till computers in
seven shops, on their own broadband, and nothing on this server can reach
them — so this cannot install anything on a till, and no patch could. What it
can do is leave nothing else to be done:

* **No branch is left with a blank on its bill.** The tick boxes look after
  themselves — Frappe stamps each branch with the field's default as the
  column is created — but the two text settings can be genuinely empty, and an
  empty one prints a bill with no word above the IMEI column. Only blanks are
  filled; a branch that has chosen something keeps it.

* **The install line is printed for each branch**, with the site's own address
  in it, so the deploy log is the list of what to run where.

After this, setting a branch up is: run one line on the till, open Settings,
and give each printer it reports a kind. The screen offers them with a kind
already guessed and a button to accept it.

Safe to run again: it writes only where a value is missing.
"""

import frappe

# Only the fields that can actually be blank.
#
# The tick boxes are not here on purpose. Frappe writes a Check column as NOT
# NULL with the field's default, so every branch already holds a real 0 or 1
# the moment the column appears — there is no "unset" to find, and a 0 written
# later is a branch saying no, which this must never overrule. The two fields
# below are text, so they can genuinely be empty, and an empty one would print
# a bill with no word above the IMEI column.
WHEN_UNSET = {
	"serial_wording": "IMEI/Serial No",
	"thermal_paper": "3 inch",
}


def execute():
	profiles = frappe.get_all("Branch Profile", fields=["name", "branch", "is_active"])
	if not profiles:
		print("  no branches on this site — nothing to prepare")
		return

	filled = _fill_the_blanks(profiles)
	print(f"  bill settings: {filled} value(s) filled in where a branch had none")
	_say_what_is_left(profiles)


def _fill_the_blanks(profiles) -> int:
	filled = 0
	for row in profiles:
		have = frappe.db.get_value("Branch Profile", row.name,
		                           list(WHEN_UNSET), as_dict=True) or {}
		missing = {field: value for field, value in WHEN_UNSET.items()
		           if have.get(field) in (None, "")}
		if not missing:
			continue
		# Written straight to the column: a Branch Profile carries warehouses
		# and accounts whose own validation has nothing to say about whether
		# the time prints on a bill, and a save here would run all of it.
		frappe.db.set_value("Branch Profile", row.name, missing, update_modified=False)
		filled += len(missing)
	if filled:
		frappe.clear_cache(doctype="Branch Profile")
	return filled


def _say_what_is_left(profiles):
	"""The one line to run on each till, and who still needs it."""
	site = frappe.utils.get_url().rstrip("/")
	line = (f"curl -fsSL {site}/assets/a3_retail/print_agent/install.sh "
	        f"| bash -s {site}")

	ready, waiting = [], []
	for row in profiles:
		if not row.is_active:
			continue
		count = frappe.db.count("Branch Printer", {"branch": row.branch, "is_active": 1})
		(ready if count else waiting).append((row.branch, count))

	for branch, count in ready:
		print(f"  {branch}: {count} printer(s) already set up")
	if not waiting:
		print("  every active branch has at least one printer — nothing left to do")
		return

	print(f"\n  {len(waiting)} branch(es) have no printer yet:")
	for branch, _count in waiting:
		print(f"    - {branch}")
	print("\n  On a LINUX till, run this once:\n")
	print(f"    {line}\n")
	print("  On a WINDOWS till the helper does not run yet. Start Chrome with")
	print("  --kiosk-printing instead, which prints to that till's default")
	print("  printer with no dialogue; the steps are in the helper's README at")
	print("  a3_retail/public/print_agent/README.md.\n")
	print("  Either way, open Settings afterwards: the printers a till reports")
	print("  are offered there with a kind already guessed — accept or change it.")
