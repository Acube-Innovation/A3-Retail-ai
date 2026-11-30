# Copyright (c) 2026, Acube Innovations Pvt Ltd and contributors
# For license information, please see license.txt
"""The used-mobile category, and the series its bills number on.

Two things a used-handset sale needs that a site does not have until this runs.

**The `USED MOBILE` group.** Filing an item there is what puts it under the
margin scheme (`utils.used.mark_used_item`), so the group has to exist before
anything can be filed in it. Items already filed there, or beneath it, are
marked now — they were saved before the rule was.

**The series.** `PT/US/26-27/` for used sales and `PT/UR/26-27/` for their
returns, added to the options the desk knows. Both start at 1: nothing has
ever been numbered on them, so there is no earlier history to carry on from.

Safe to run again: whatever is already there is left as it is.
"""

import frappe

from a3_retail.utils.used import RETURN_SERIES, SALE_SERIES, USED_GROUP


def execute():
	made = _group()
	marked = _mark_items()
	added = _series_options()
	frappe.db.commit()

	print(f"  {USED_GROUP} group: {'created' if made else 'already there'}")
	print(f"  {marked} item(s) under it put on the margin scheme")
	print(f"  used series: {', '.join(added) if added else 'already known'}")


def _group() -> bool:
	if frappe.db.exists("Item Group", USED_GROUP):
		return False
	parent = (frappe.db.get_value("Item Group", {"is_group": 1, "parent_item_group": ""}, "name")
	          or frappe.db.get_value("Item Group", {"is_group": 1}, "name"))
	doc = frappe.new_doc("Item Group")
	doc.item_group_name = USED_GROUP
	doc.parent_item_group = parent
	doc.is_group = 0
	doc.flags.ignore_permissions = True
	doc.insert(ignore_permissions=True)
	return True


def _mark_items() -> int:
	if not frappe.db.has_column("Item", "a3_is_margin_scheme"):
		return 0
	top = frappe.db.get_value("Item Group", USED_GROUP, ["lft", "rgt"], as_dict=True)
	if not top:
		return 0
	names = frappe.db.sql_list(
		"""select i.name from `tabItem` i
		   join `tabItem Group` g on g.name = i.item_group
		   where g.lft >= %s and g.rgt <= %s
		     and ifnull(i.a3_is_margin_scheme, 0) = 0""", (top.lft, top.rgt))
	for name in names:
		frappe.db.set_value("Item", name, "a3_is_margin_scheme", 1,
		                    update_modified=False)
	return len(names)


def _series_options() -> list[str]:
	from frappe.custom.doctype.property_setter.property_setter import (
		make_property_setter,
	)

	current = frappe.db.get_value(
		"Property Setter",
		{"doc_type": "Sales Invoice", "field_name": "naming_series",
		 "property": "options"}, "value")
	if not current:
		current = frappe.get_meta("Sales Invoice").get_field("naming_series").options or ""
	lines = current.split("\n")
	added = [series for series in (SALE_SERIES, RETURN_SERIES) if series not in lines]
	if added:
		make_property_setter(
			"Sales Invoice", "naming_series", "options",
			"\n".join(lines + added), "Text", validate_fields_for_doctype=False)
	return added
