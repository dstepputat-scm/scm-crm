# Copyright (c) 2026, Speed Care Mineral GmbH
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import add_days, getdate, today

from scm_crm.crm.constants import ORG_DOCTYPES
from scm_crm.crm.timeline import org_links_of_contact, update_last_activity


class SCMAktivitaet(Document):
	def validate(self):
		self.subject = (self.subject or "").strip()
		if self.reference_doctype and self.reference_doctype not in ORG_DOCTYPES:
			frappe.throw(_("An activity can only refer to a prospect, customer or supplier."))
		if self.reference_name and not self.reference_doctype:
			frappe.throw(_("Please select the reference type."))
		if not self.reference_name and self.contact:
			links = org_links_of_contact(self.contact)
			if links:
				self.reference_doctype, self.reference_name = links[0]
		if not self.reference_name and not self.contact:
			frappe.throw(_("Please select an organization or a person."), title=_("Missing information"))

	def on_update(self):
		update_last_activity(self.reference_doctype, self.reference_name)
		before = self.get_doc_before_save()
		if before and (before.reference_doctype, before.reference_name) != (
			self.reference_doctype,
			self.reference_name,
		):
			update_last_activity(before.reference_doctype, before.reference_name)

	def on_trash(self):
		self.flags.update_after_delete = (self.reference_doctype, self.reference_name)

	def after_delete(self):
		update_last_activity(*self.flags.update_after_delete)

	@frappe.whitelist()
	def accept_suggestion(self, row_name: str, due_date: str | None = None, allocated_to: str | None = None):
		"""Turn a suggested task into a ToDo (one tap in the app)."""
		row = next((r for r in self.suggestions if r.name == row_name), None)
		if not row:
			frappe.throw(_("Suggestion not found."))
		if row.status == "Accepted" and row.todo:
			return row.todo
		todo = create_follow_up(
			description=row.description,
			date=due_date or row.due_date,
			allocated_to=allocated_to or frappe.session.user,
			reference_doctype=self.reference_doctype,
			reference_name=self.reference_name,
		)
		row.status = "Accepted"
		row.todo = todo
		if due_date:
			row.due_date = due_date
		self.save()
		return todo

	@frappe.whitelist()
	def dismiss_suggestion(self, row_name: str):
		row = next((r for r in self.suggestions if r.name == row_name), None)
		if row and row.status == "Open":
			row.status = "Dismissed"
			self.save()


def create_follow_up(description, date, allocated_to, reference_doctype=None, reference_name=None) -> str:
	"""Create a follow-up (ERPNext ToDo). Mandatory: description, responsible, due date."""
	description = (description or "").strip()
	if not description or not allocated_to:
		frappe.throw(_("A follow-up needs a description and a responsible person."))
	if not date:
		days = frappe.db.get_single_value("SCM CRM Settings", "default_follow_up_days") or 7
		date = add_days(today(), days)
	todo = frappe.get_doc(
		{
			"doctype": "ToDo",
			"description": description,
			"date": getdate(date),
			"allocated_to": allocated_to,
			"assigned_by": frappe.session.user,
			"reference_type": reference_doctype,
			"reference_name": reference_name,
			"status": "Open",
			"priority": "Medium",
		}
	)
	todo.insert()
	return todo.name
