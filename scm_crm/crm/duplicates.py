"""Duplicate detection across Customer, Supplier, SCM Interessent and Contact.

Criteria (Übergabe, Punkt 4):
- e-mail: exact, case-insensitive
- phone: normalised to E.164
- company name: fuzzy, ignoring legal forms (GmbH, Ltd, LLC, ...)
- e-mail domain (free-mail providers excluded)
"""

import frappe

from scm_crm.crm.constants import ORG_DOCTYPES, ORG_FIELDS, PROSPECT, SETTINGS
from scm_crm.crm.timeline import org_links_of_contact
from scm_crm.utils.normalize import (
	COMPANY_MATCH_THRESHOLD,
	company_similarity,
	email_domain,
	normalize_email,
	normalize_phone,
	phone_digits_tail,
	website_domain,
)

SCORE_EMAIL = 100
SCORE_PHONE = 95
SCORE_DOMAIN = 80
MAX_RESULTS = 8


class _Collector:
	"""Collects matches per record and keeps the best score and all reasons."""

	def __init__(self):
		self.items: dict[tuple[str, str], dict] = {}

	def add(self, doctype: str, name: str, score: int, reason: str, detail: str = ""):
		key = (doctype, name)
		item = self.items.setdefault(
			key, {"doctype": doctype, "name": name, "score": 0, "reasons": [], "details": []}
		)
		item["score"] = max(item["score"], score)
		if reason not in item["reasons"]:
			item["reasons"].append(reason)
		if detail and detail not in item["details"]:
			item["details"].append(detail)

	def result(self) -> list[dict]:
		return sorted(self.items.values(), key=lambda i: -i["score"])


def find_duplicates(
	*,
	company: str | None = None,
	emails: list[str] | None = None,
	phones: list[str] | None = None,
	website: str | None = None,
	country_code: str | None = None,
	exclude: list[tuple[str, str]] | None = None,
) -> dict:
	"""Return {"organizations": [...], "persons": [...]} of possible duplicates."""
	emails = [normalize_email(e) for e in (emails or []) if normalize_email(e)]
	region = country_code or frappe.db.get_single_value(SETTINGS, "default_phone_region") or "DE"
	phones_e164 = {p for p in (normalize_phone(x, region) for x in (phones or [])) if p}

	orgs, persons = _Collector(), _Collector()

	# 1. E-mail (exact)
	for contact, email in _contacts_by_email(emails):
		persons.add("Contact", contact, SCORE_EMAIL, "email", email)

	# 2. Phone (E.164)
	for contact, phone in _contacts_by_phone(phones_e164, region):
		persons.add("Contact", contact, SCORE_PHONE, "phone", phone)

	# Organizations of matching persons are duplicates as well.
	for person in list(persons.items.values()):
		for doctype, name in org_links_of_contact(person["name"]):
			for reason in person["reasons"]:
				orgs.add(doctype, name, person["score"], reason, ", ".join(person["details"]))

	# 3. Company name (fuzzy)
	if company:
		for doctype, name, title, score in _orgs_by_name(company):
			orgs.add(doctype, name, score, "company_name", title)

	# 4. E-mail / website domain
	domains = {d for d in (email_domain(e) for e in emails) if d}
	if website_domain(website):
		domains.add(website_domain(website))
	for domain in domains:
		for doctype, name in _orgs_by_domain(domain):
			orgs.add(doctype, name, SCORE_DOMAIN, "domain", domain)
		for contact in _contacts_by_domain(domain):
			persons.add("Contact", contact, SCORE_DOMAIN - 10, "domain", domain)

	excluded = set(exclude or [])
	result_orgs = [o for o in orgs.result() if (o["doctype"], o["name"]) not in excluded][:MAX_RESULTS]
	result_persons = [p for p in persons.result() if ("Contact", p["name"]) not in excluded][:MAX_RESULTS]
	_add_titles(result_orgs, result_persons)
	return {"organizations": result_orgs, "persons": result_persons}


# --- queries ------------------------------------------------------------------------------------


def _contacts_by_email(emails: list[str]) -> list[tuple[str, str]]:
	if not emails:
		return []
	rows = frappe.get_all(
		"Contact Email",
		filters={"parenttype": "Contact", "email_id": ["in", emails]},
		fields=["parent", "email_id"],
	)
	return [(r.parent, r.email_id.lower()) for r in rows]


def _contacts_by_phone(phones_e164: set[str], region: str) -> list[tuple[str, str]]:
	found = []
	for phone in phones_e164:
		tail = phone_digits_tail(phone)
		if not tail:
			continue
		# Cheap pre-filter on the last digits, exact comparison in Python.
		rows = frappe.db.sql(
			"""select parent, phone from `tabContact Phone`
			where parenttype = 'Contact' and regexp_replace(phone, '[^0-9]', '') like %s""",
			(f"%{tail}",),
			as_dict=True,
		)
		for r in rows:
			if normalize_phone(r.phone, region) == phone:
				found.append((r.parent, phone))
	return found


def _orgs_by_name(company: str) -> list[tuple[str, str, str, int]]:
	found = []
	for doctype in ORG_DOCTYPES:
		title_field = ORG_FIELDS[doctype]["title"]
		filters = {"converted_to_name": ["is", "not set"]} if doctype == PROSPECT else {}
		if doctype in ("Customer", "Supplier"):
			filters["disabled"] = 0
		for row in frappe.get_all(doctype, filters=filters, fields=["name", f"{title_field} as title"]):
			score = company_similarity(company, row.title)
			if score >= COMPANY_MATCH_THRESHOLD:
				found.append((doctype, row.name, row.title, score))
	return found


def _orgs_by_domain(domain: str) -> list[tuple[str, str]]:
	found = []
	for name in frappe.get_all(
		PROSPECT, filters={"email_domain": domain, "converted_to_name": ["is", "not set"]}, pluck="name"
	):
		found.append((PROSPECT, name))
	for doctype in ORG_DOCTYPES:
		website_field = ORG_FIELDS[doctype]["website"]
		for row in frappe.get_all(
			doctype, filters={website_field: ["like", f"%{domain}%"]}, fields=["name", website_field]
		):
			if website_domain(row.get(website_field)) == domain and (doctype, row.name) not in found:
				found.append((doctype, row.name))
	return found


def _contacts_by_domain(domain: str) -> list[str]:
	return list(
		{
			r.parent
			for r in frappe.get_all(
				"Contact Email",
				filters={"parenttype": "Contact", "email_id": ["like", f"%@{domain}"]},
				fields=["parent"],
				limit=50,
			)
		}
	)


def _add_titles(orgs: list[dict], persons: list[dict]) -> None:
	for o in orgs:
		f = ORG_FIELDS[o["doctype"]]
		values = frappe.db.get_value(
			o["doctype"], o["name"], [f["title"], f["country"], f["status"]], as_dict=True
		) or {}
		o["title"] = values.get(f["title"]) or o["name"]
		o["country"] = values.get(f["country"])
		o["status"] = values.get(f["status"])
	for p in persons:
		c = frappe.db.get_value(
			"Contact", p["name"], ["first_name", "last_name", "company_name", "email_id"], as_dict=True
		) or {}
		p["title"] = " ".join(x for x in (c.get("first_name"), c.get("last_name")) if x) or p["name"]
		p["company_name"] = c.get("company_name")
		p["email"] = c.get("email_id")
		p["organizations"] = [
			{"doctype": dt, "name": n, "title": _org_title(dt, n)} for dt, n in org_links_of_contact(p["name"])
		]


def _org_title(doctype: str, name: str) -> str:
	return frappe.db.get_value(doctype, name, ORG_FIELDS[doctype]["title"]) or name
