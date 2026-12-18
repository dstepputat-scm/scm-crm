"""Access checks for the CRM app."""

import frappe
from frappe import _

from scm_crm.crm.constants import CRM_ROLE


def has_app_permission() -> bool:
	if frappe.session.user == "Guest":
		return False
	roles = frappe.get_roles()
	return CRM_ROLE in roles or "System Manager" in roles or frappe.session.user == "Administrator"


def check_app_permission() -> None:
	"""Raise if the current user may not use the CRM app."""
	if frappe.session.user == "Guest":
		raise frappe.AuthenticationError(_("Please log in."))
	if not has_app_permission():
		frappe.throw(_("You need the role \"CRM User\" to use the CRM."), frappe.PermissionError)
