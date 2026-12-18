"""Keeps "last activity" and "next follow-up" of organizations up to date."""

import frappe

from scm_crm.crm.constants import ACTIVITY, ORG_DOCTYPES, ORG_FIELDS


def org_links_of_contact(contact: str) -> list[tuple[str, str]]:
	"""(doctype, name) of all CRM organizations a Contact is linked to."""
	if not contact:
		return []
	rows = frappe.get_all(
		"Dynamic Link",
		filters={"parenttype": "Contact", "parent": contact, "link_doctype": ["in", ORG_DOCTYPES]},
		fields=["link_doctype", "link_name"],
		order_by="idx asc",
	)
	return [(r.link_doctype, r.link_name) for r in rows]


def update_last_activity(doctype: str | None, name: str | None) -> None:
	if not doctype or not name or doctype not in ORG_DOCTYPES:
		return
	if not frappe.db.exists(doctype, name):
		return
	last = frappe.get_all(
		ACTIVITY,
		filters={"reference_doctype": doctype, "reference_name": name, "docstatus": ["<", 2]},
		pluck="activity_date",
		order_by="activity_date desc",
		limit=1,
	)
	last = last[0] if last else None
	frappe.db.set_value(doctype, name, ORG_FIELDS[doctype]["last_activity"], last, update_modified=False)


def update_next_follow_up(doctype: str | None, name: str | None) -> None:
	if not doctype or not name or doctype not in ORG_DOCTYPES:
		return
	if not frappe.db.exists(doctype, name):
		return
	nxt = frappe.get_all(
		"ToDo",
		filters={"reference_type": doctype, "reference_name": name, "status": "Open", "date": ["is", "set"]},
		pluck="date",
		order_by="date asc",
		limit=1,
	)
	nxt = nxt[0] if nxt else None
	frappe.db.set_value(doctype, name, ORG_FIELDS[doctype]["next_follow_up"], nxt, update_modified=False)


def on_todo_change(doc, method=None):
	"""doc_events hook for ToDo (on_update, on_trash)."""
	update_next_follow_up(doc.reference_type, doc.reference_name)
	before = doc.get_doc_before_save() if method == "on_update" else None
	if before and (before.reference_type, before.reference_name) != (doc.reference_type, doc.reference_name):
		update_next_follow_up(before.reference_type, before.reference_name)
