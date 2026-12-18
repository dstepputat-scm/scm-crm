"""Status rules shared by SCM Interessent, Customer and Supplier."""

import frappe
from frappe import _

from scm_crm.crm.constants import ORG_FIELDS, PROSPECT, STATUS_DORMANT, STATUS_NEW


def missing_fields_for_status(doctype: str, doc) -> list[str]:
	"""Labels of fields that must be filled before the status may leave "New".

	Quick capture only needs name and company or e-mail; everything else is checked
	from "In Contact" onwards (see Übergabe, Pflichtfelder).
	"""
	fields = ORG_FIELDS[doctype]
	status = doc.get(fields["status"])
	if not status or status == STATUS_NEW:
		return []

	required = [
		(fields["type"], _("Type")),
		(fields["country"], _("Country")),
		(fields["account_manager"], _("Responsible")),
	]
	if doctype == PROSPECT:
		required.append((fields["source"], _("Source")))
	return [label for fieldname, label in required if not doc.get(fieldname)]


def validate_org_status(doctype: str, doc, *, enforce_required: bool = True) -> None:
	"""Validate the CRM status of an organization document.

	For Customer and Supplier, enforce_required is False: existing master data must stay
	editable in Desk even if older records lack CRM fields. The CRM screens check those
	fields themselves before saving.
	"""
	fields = ORG_FIELDS[doctype]
	status = doc.get(fields["status"])
	if status == STATUS_DORMANT and not (doc.get(fields["dormant_reason"]) or "").strip():
		frappe.throw(_("Please enter a reason for the status \"Dormant\"."), title=_("Reason missing"))

	if enforce_required:
		missing = missing_fields_for_status(doctype, doc)
		if missing:
			frappe.throw(
				_("Before changing the status to \"{0}\", please fill in: {1}").format(
					_(status), ", ".join(missing)
				),
				title=_("Missing information"),
			)


def on_customer_validate(doc, method=None):
	if doc.get("scm_status"):
		validate_org_status("Customer", doc, enforce_required=False)


def on_supplier_validate(doc, method=None):
	if doc.get("scm_status"):
		validate_org_status("Supplier", doc, enforce_required=False)
