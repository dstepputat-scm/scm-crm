# Copyright (c) 2026, Speed Care Mineral GmbH
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document

from scm_crm.crm.constants import PROSPECT
from scm_crm.crm.status import validate_org_status
from scm_crm.utils.normalize import normalize_website, website_domain

# Fields that may still change after conversion (bookkeeping only).
_EDITABLE_AFTER_CONVERSION = {"last_activity", "next_follow_up", "modified", "modified_by"}


class SCMInteressent(Document):
	def validate(self):
		self.organization_name = (self.organization_name or "").strip()
		self.website = normalize_website(self.website)
		if self.email_domain:
			self.email_domain = self.email_domain.strip().lower().lstrip("@")
		elif self.website:
			self.email_domain = website_domain(self.website)
		validate_org_status(PROSPECT, self)
		self._protect_converted()

	def _protect_converted(self):
		"""A converted prospect is kept as a reference only and must not be edited."""
		if self.is_new() or not self.converted_to_name:
			return
		before = self.get_doc_before_save()
		if not before or not before.converted_to_name:
			return  # this save performs the conversion
		changed = [
			df.fieldname
			for df in self.meta.fields
			if df.fieldname not in _EDITABLE_AFTER_CONVERSION
			and df.fieldtype not in ("Section Break", "Column Break", "Tab Break", "Table MultiSelect")
			and self.get(df.fieldname) != before.get(df.fieldname)
		]
		if changed:
			frappe.throw(
				_("This prospect was converted to {0} {1} and can no longer be edited.").format(
					_(self.converted_to_doctype), self.converted_to_name
				)
			)
