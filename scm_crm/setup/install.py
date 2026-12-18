"""Install / migrate hooks."""

import frappe
from frappe.permissions import setup_custom_perms

from scm_crm.crm.constants import CRM_ROLE

# Rights of the role "CRM User" on standard doctypes. Only ever adds rights, never removes any.
STANDARD_DOCTYPE_RIGHTS = {
	"Customer": ("read", "write", "report", "export", "print", "email"),
	"Supplier": ("read", "write", "report", "export", "print", "email"),
	"Contact": ("read", "write", "create", "report", "export", "print", "email", "share"),
	"Address": ("read", "write", "create", "report", "export", "print", "email", "share"),
	"Customer Group": ("read",),
	"Supplier Group": ("read",),
	"Territory": ("read",),
	"Currency": ("read",),
}


def after_install():
	after_migrate()


def after_migrate():
	ensure_role()
	ensure_permissions()


def ensure_role():
	"""The role also comes as fixture; this covers a fresh install before fixtures are synced."""
	if not frappe.db.exists("Role", CRM_ROLE):
		frappe.get_doc({"doctype": "Role", "role_name": CRM_ROLE, "desk_access": 1}).insert(
			ignore_permissions=True
		)


def ensure_permissions():
	for doctype, rights in STANDARD_DOCTYPE_RIGHTS.items():
		if frappe.db.exists("DocType", doctype):
			grant(doctype, CRM_ROLE, rights)


def grant(doctype: str, role: str, rights: tuple[str, ...]) -> None:
	"""Idempotently grant rights at permlevel 0.

	setup_custom_perms() first copies the standard permissions of the doctype into Custom
	DocPerm (exactly what the Role Permission Manager does), so all other roles keep their rights.
	"""
	setup_custom_perms(doctype)
	name = frappe.db.get_value(
		"Custom DocPerm", {"parent": doctype, "role": role, "permlevel": 0, "if_owner": 0}, "name"
	)
	if name:
		perm = frappe.get_doc("Custom DocPerm", name)
		missing = [r for r in rights if not perm.get(r)]
		if not missing:
			return
		for r in missing:
			perm.set(r, 1)
		perm.save(ignore_permissions=True)
	else:
		perm = frappe.get_doc(
			{
				"doctype": "Custom DocPerm",
				"parent": doctype,
				"parenttype": "DocType",
				"parentfield": "permissions",
				"role": role,
				"permlevel": 0,
				**dict.fromkeys(rights, 1),
			}
		)
		perm.insert(ignore_permissions=True)
	frappe.clear_cache(doctype=doctype)
