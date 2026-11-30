# Copyright (c) 2026, Acube Innovations Pvt Ltd and contributors
# For license information, please see license.txt
"""Write the report folders for the myBillBook-shaped reports.

`utils.book_reports.REPORTS` is the one place those reports are declared. A
Frappe report still needs its three files on disk — a `.json` so it is
installed, a `.py` the runner calls and a `.js` naming its filters — and these
are those, written from the table so the two can never disagree.

A developer's tool, run after the table changes; the files it writes are
committed like any other:

    bench --site <site> execute a3_retail.setup.book_reports.write_files
"""

import json
import os

import frappe

from a3_retail.utils.book_reports import MODULE, REPORTS

HEADER = "# Copyright (c) 2026, Acube Innovations Pvt Ltd and contributors\n" \
         "# For license information, please see license.txt\n"

DEFAULTS = {
	"today": "frappe.datetime.get_today()",
	"week_start": "frappe.datetime.week_start()",
}


def write_files():
	root = os.path.join(frappe.get_module_path(MODULE), "report")
	for name, spec in REPORTS.items():
		slug = frappe.scrub(name)
		folder = os.path.join(root, slug)
		os.makedirs(folder, exist_ok=True)
		_write(os.path.join(folder, "__init__.py"), "")
		_write(os.path.join(folder, f"{slug}.py"),
		       f'{HEADER}"""{name} — {spec["description"]}\n\n'
		       f'Declared in `a3_retail.utils.book_reports`; change it there."""\n\n'
		       f"from a3_retail.utils.book_reports import execute_for\n\n\n"
		       f"def execute(filters=None):\n"
		       f"\treturn execute_for({json.dumps(name)}, filters)\n")
		_write(os.path.join(folder, f"{slug}.js"), _js(name, spec))
		_write(os.path.join(folder, f"{slug}.json"), _json(name, spec))
	print(f"  {len(REPORTS)} report folder(s) written under {root}")


def _write(path, body):
	with open(path, "w", encoding="utf-8") as handle:
		handle.write(body)


def _js(name, spec) -> str:
	blocks = []
	for row in spec["filters"]:
		lines = [f'fieldname: "{row["fieldname"]}"', f'label: __("{row["label"]}")',
		         f'fieldtype: "{row["fieldtype"]}"']
		if row.get("options"):
			lines.append("options: " + json.dumps(row["options"]))
		default = row.get("default")
		if default in DEFAULTS:
			lines.append("default: " + DEFAULTS[default])
		elif default is not None:
			lines.append("default: " + json.dumps(default))
		if row.get("reqd"):
			lines.append("reqd: 1")
		blocks.append("\t\t{ " + ", ".join(lines) + " },")
	return ("// Copyright (c) 2026, Acube Innovations Pvt Ltd and contributors\n"
	        "// Written by a3_retail.setup.book_reports from utils/book_reports.py.\n"
	        f"frappe.query_reports[{json.dumps(name)}] = {{\n\tfilters: [\n"
	        + "\n".join(blocks) + "\n\t],\n};\n")


def _json(name, spec) -> str:
	return json.dumps({
		"add_total_row": 0, "columns": [],
		"creation": "2026-11-30 09:00:00.000000", "disabled": 0, "docstatus": 0,
		"doctype": "Report", "filters": [], "idx": 0, "is_standard": "Yes",
		"letter_head": None, "modified": "2026-11-30 09:00:00.000000",
		"modified_by": "Administrator", "module": MODULE, "name": name,
		"owner": "Administrator", "prepared_report": 0,
		"ref_doctype": spec["ref_doctype"], "report_name": name,
		"report_type": "Script Report",
		"roles": [{"role": role} for role in spec["roles"]],
	}, indent=1) + "\n"
