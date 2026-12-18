"""Daily job: suggest "Dormant" for organizations without activity.

Only notifies the responsible person; the status itself is never changed automatically.
"""

import frappe
from frappe import _
from frappe.utils import add_days, add_months, getdate, today

from scm_crm.crm.constants import ORG_DOCTYPES, ORG_FIELDS, SETTINGS, STATUS_DORMANT

# Do not remind about the same organization more often than this.
REMIND_INTERVAL_DAYS = 30


def dormant_candidates(doctype: str, cutoff) -> list[dict]:
	"""Organizations with a CRM status other than Dormant and no activity since cutoff."""
	f = ORG_FIELDS[doctype]
	rows = frappe.get_all(
		doctype,
		filters={
			f["status"]: ["not in", ["", STATUS_DORMANT]],
			f["account_manager"]: ["is", "set"],
		},
		fields=["name", f["title"] + " as title", f["account_manager"] + " as owner_user",
		        f["last_activity"] + " as last_activity", "creation"],
	)
	cutoff = getdate(cutoff)
	return [
		r
		for r in rows
		if (getdate(r.last_activity) if r.last_activity else getdate(r.creation)) < cutoff
	]


def _recently_reminded(doctype: str, name: str, user: str) -> bool:
	return bool(
		frappe.db.exists(
			"Notification Log",
			{
				"document_type": doctype,
				"document_name": name,
				"for_user": user,
				"type": "Alert",
				"subject": ["like", f"%{_(STATUS_DORMANT)}%"],
				"creation": [">", add_days(today(), -REMIND_INTERVAL_DAYS)],
			},
		)
	)


def suggest_dormant():
	months = frappe.db.get_single_value(SETTINGS, "dormant_after_months") or 12
	cutoff = add_months(today(), -int(months))
	for doctype in ORG_DOCTYPES:
		for row in dormant_candidates(doctype, cutoff):
			if _recently_reminded(doctype, row.name, row.owner_user):
				continue
			frappe.get_doc(
				{
					"doctype": "Notification Log",
					"for_user": row.owner_user,
					"type": "Alert",
					"document_type": doctype,
					"document_name": row.name,
					# The translated status name in the subject is used by _recently_reminded().
					"subject": _("No activity for {0} months: set {1} to \"{2}\"?").format(
						months, frappe.bold(row.title or row.name), _(STATUS_DORMANT)
					),
				}
			).insert(ignore_permissions=True)
	frappe.db.commit()
