"""Quick capture: business card + voice note -> prospect, person, address, activity.

Flow
1. The device uploads a capture (photos, audio, entered data) -> SCM Erfassung "Pending".
   The client generates the name (UUID), so repeated uploads after a network loss are harmless.
2. Card recognition runs in the background -> "To Review".
3. The user checks the fields, decides on duplicates and saves -> records are created in one
   transaction, the capture becomes "Saved". The voice note is processed afterwards.
"""

import json
import re

import frappe
from frappe import _
from frappe.utils import now_datetime

from scm_crm.ai.claude import ClaudeError, extract_business_card
from scm_crm.ai.voice import enqueue_voice_note, read_file
from scm_crm.crm.constants import (
	ACTIVITY,
	ACTIVITY_TRADE_FAIR,
	CAPTURE,
	ORG_DOCTYPES,
	ORG_FIELDS,
	PROSPECT,
	ROLE_SALES,
	SETTINGS,
	SOURCE_TRADE_FAIR,
	STATUS_NEW,
)
from scm_crm.utils.normalize import email_domain, normalize_email, normalize_phone, website_domain

UUID_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
FILE_FIELDS = ("card_front", "card_back", "audio")
MAX_FILE_BYTES = 20 * 1024 * 1024


# --- 1. upload ------------------------------------------------------------------------------------


def create_capture(client_uuid: str, meta: dict, files: dict[str, tuple[str, bytes]]) -> dict:
	"""Create (or return the existing) capture. files: field -> (file name, content)."""
	client_uuid = (client_uuid or "").lower()
	if not UUID_RE.match(client_uuid):
		frappe.throw(_("Invalid capture ID."))

	if frappe.db.exists(CAPTURE, client_uuid):
		doc = frappe.get_doc(CAPTURE, client_uuid)
		if doc.captured_by != frappe.session.user:
			frappe.throw(_("Invalid capture ID."))
		return {"name": doc.name, "status": doc.status, "duplicate_upload": True}

	doc = frappe.new_doc(CAPTURE)
	doc.name = client_uuid
	doc.flags.name_set = True
	doc.status = "Pending"
	doc.captured_by = frappe.session.user
	doc.captured_at = meta.get("captured_at") or now_datetime()
	doc.source = meta.get("source") or ""
	doc.trade_fair = meta.get("trade_fair") or None
	doc.occasion = (meta.get("occasion") or "")[:140]
	doc.form_data = json.dumps(meta.get("form_data") or {}, ensure_ascii=False)
	doc.insert()

	for field in FILE_FIELDS:
		if field in files:
			filename, content = files[field]
			if len(content) > MAX_FILE_BYTES:
				frappe.throw(_("The file {0} is too large.").format(filename))
			doc.db_set(field, _save_file(content, filename, CAPTURE, doc.name, field))

	if doc.card_front:
		enqueue_recognition(doc.name)
	else:
		doc.db_set("status", "To Review")
	return {"name": doc.name, "status": doc.status, "duplicate_upload": False}


def _save_file(content: bytes, filename: str, doctype: str, name: str, field: str) -> str:
	file_doc = frappe.get_doc(
		{
			"doctype": "File",
			"file_name": filename,
			"content": content,
			"attached_to_doctype": doctype,
			"attached_to_name": name,
			"attached_to_field": field,
			"is_private": 1,
		}
	)
	file_doc.insert(ignore_permissions=True)
	return file_doc.file_url


# --- 2. recognition ---------------------------------------------------------------------------------


def enqueue_recognition(capture: str) -> None:
	frappe.db.set_value(CAPTURE, capture, {"status": "Recognizing", "error": None})
	frappe.enqueue(
		"scm_crm.crm.capture.recognize",
		queue="default",
		timeout=600,
		enqueue_after_commit=True,
		job_id=f"scm_card_{capture}",
		deduplicate=True,
		capture=capture,
	)


def recognize(capture: str) -> None:
	doc = frappe.get_doc(CAPTURE, capture)
	try:
		front, _name, mime = read_file(doc.card_front)
		back = read_file(doc.card_back)[0] if doc.card_back else None
		data = extract_business_card(front, back, mime)
		usage = data.pop("_usage", {})
		doc.db_set({"card_data": json.dumps(data, ensure_ascii=False), "card_usage": json.dumps(usage),
		            "status": "To Review", "error": None})
	except ClaudeError as e:
		doc.db_set({"status": "To Review", "error": str(e)[:1000]})
	except Exception:
		frappe.db.rollback()
		frappe.log_error(title=f"SCM card recognition {capture}")
		frappe.db.set_value(CAPTURE, capture, {"status": "To Review",
		                    "error": _("Card recognition failed, please enter the data manually.")})
	frappe.db.commit()
	frappe.publish_realtime("scm_capture_updated", {"name": capture}, user=doc.captured_by)


# --- 3. save ----------------------------------------------------------------------------------------


def save_capture(capture: str, payload: dict) -> dict:
	"""Create or update organization, person, address and activity from a reviewed capture.

	payload = {
	  "person": {first_name, last_name, title, job_title, emails: [], phones: [], mobile},
	  "organization": {company, org_type, country, website, crm_role},
	  "address": {street, postal_code, city, state, country},
	  "attach_to": {"organization": {"doctype", "name"} | None, "contact": name | None},
	  "activity": {subject, details},
	}
	Runs inside the request transaction: if anything fails, nothing is kept.
	"""
	doc = frappe.get_doc(CAPTURE, capture)
	if doc.status == "Saved":
		return _result(doc)
	if doc.captured_by != frappe.session.user and "System Manager" not in frappe.get_roles():
		frappe.throw(_("This capture belongs to another user."), frappe.PermissionError)

	person = _clean_person(payload.get("person") or {})
	org = payload.get("organization") or {}
	attach = payload.get("attach_to") or {}
	company = (org.get("company") or "").strip()

	full_name = " ".join(x for x in (person["first_name"], person["last_name"]) if x)
	if not full_name:
		frappe.throw(_("Please enter the name of the person."), title=_("Missing information"))
	if not company and not person["emails"]:
		frappe.throw(_("Please enter a company or an e-mail address."), title=_("Missing information"))

	org_doctype, org_name = _resolve_organization(doc, org, attach.get("organization"), company, full_name, person)
	region = _country_code(org.get("country")) or frappe.db.get_single_value(SETTINGS, "default_phone_region")
	contact = _resolve_contact(attach.get("contact"), person, company, org_doctype, org_name, region)
	address = _create_address(payload.get("address") or {}, company or full_name, org_doctype, org_name)
	activity_data = dict(payload.get("activity") or {})
	if person["rejected_phones"]:
		note = _("Phone numbers that could not be stored: {0}").format(", ".join(person["rejected_phones"]))
		activity_data["details"] = "\n".join(x for x in (activity_data.get("details"), note) if x)
	activity = _create_activity(doc, activity_data, org_doctype, org_name, contact, company or full_name)

	doc.status = "Saved"
	doc.result_doctype = org_doctype
	doc.result_name = org_name
	doc.result_contact = contact
	doc.result_activity = activity.name
	doc.save(ignore_permissions=True)

	if activity.audio:
		enqueue_voice_note(activity.name)
	result = _result(doc)
	result["address"] = address
	return result


def _result(doc) -> dict:
	return {
		"capture": doc.name,
		"organization": {"doctype": doc.result_doctype, "name": doc.result_name},
		"contact": doc.result_contact,
		"activity": doc.result_activity,
	}


def _clean_person(p: dict) -> dict:
	def s(key):
		return (p.get(key) or "").strip()

	emails = []
	for e in p.get("emails") or []:
		e = normalize_email(e)
		if e and "@" in e and e not in emails:
			emails.append(e)
	phones = [x.strip() for x in p.get("phones") or [] if (x or "").strip()]
	return {
		"first_name": s("first_name"),
		"last_name": s("last_name"),
		"title": s("title"),
		"job_title": s("job_title"),
		"emails": emails,
		"phones": phones,
		"mobile": s("mobile"),
		"rejected_phones": [],
	}


def _resolve_organization(capture, org: dict, attach_org: dict | None, company: str, full_name: str, person: dict):
	if attach_org and attach_org.get("doctype") and attach_org.get("name"):
		doctype, name = attach_org["doctype"], attach_org["name"]
		if doctype not in ORG_DOCTYPES or not frappe.db.exists(doctype, name):
			frappe.throw(_("The selected organization does not exist."))
		frappe.get_doc(doctype, name).check_permission("read")
		_fill_empty_org_fields(doctype, name, org, capture)
		return doctype, name

	prospect = frappe.new_doc(PROSPECT)
	prospect.organization_name = company or full_name
	prospect.org_type = org.get("org_type") or None
	prospect.crm_role = org.get("crm_role") or ROLE_SALES
	prospect.country = _country(org.get("country"))
	prospect.website = (org.get("website") or "").strip()
	prospect.email_domain = website_domain(prospect.website) or next(
		(d for d in (email_domain(e) for e in person["emails"]) if d), ""
	)
	prospect.status = STATUS_NEW
	prospect.account_manager = capture.captured_by
	prospect.source = capture.source or None
	prospect.trade_fair = capture.trade_fair
	prospect.insert()
	return PROSPECT, prospect.name


def _fill_empty_org_fields(doctype: str, name: str, org: dict, capture) -> None:
	"""Only fills empty fields of an existing organization; never overwrites master data."""
	f = ORG_FIELDS[doctype]
	current = frappe.db.get_value(doctype, name, [f["country"], f["website"]], as_dict=True) or {}
	updates = {}
	if not current.get(f["country"]) and _country(org.get("country")):
		updates[f["country"]] = _country(org.get("country"))
	if not current.get(f["website"]) and (org.get("website") or "").strip():
		updates[f["website"]] = org["website"].strip()
	if updates:
		doc = frappe.get_doc(doctype, name)
		doc.update(updates)
		doc.save()


def _country(value: str | None) -> str | None:
	"""Accept a Country name or an ISO alpha-2 code."""
	value = (value or "").strip()
	if not value:
		return None
	if frappe.db.exists("Country", value):
		return value
	if len(value) == 2:
		return frappe.db.get_value("Country", {"code": value.lower()}, "name")
	return None


def _country_code(value: str | None) -> str | None:
	country = _country(value)
	code = frappe.db.get_value("Country", country, "code") if country else None
	return code.upper() if code else None


def _salutation(title: str) -> str | None:
	t = (title or "").replace(".", "").strip()
	return t if t and frappe.db.exists("Salutation", t) else None


def storable_phone(number: str, region: str | None) -> str:
	"""A phone number in a form Frappe accepts, or "" if it cannot be stored.

	Keeps the number as printed if valid; otherwise tries the E.164 form
	("+971 4 555 1234 ext. 12" -> "+97145551234").
	"""
	from frappe.utils import validate_phone_number

	number = (number or "").strip()
	if validate_phone_number(number):
		return number
	e164 = normalize_phone(number, region)
	return e164 if e164 and validate_phone_number(e164) else ""


def _resolve_contact(
	existing: str | None, person: dict, company: str, org_doctype: str, org_name: str, region: str | None
) -> str:
	if existing:
		if not frappe.db.exists("Contact", existing):
			frappe.throw(_("The selected person does not exist."))
		contact = frappe.get_doc("Contact", existing)
		contact.check_permission("write")
	else:
		contact = frappe.new_doc("Contact")
		contact.first_name = person["first_name"] or person["last_name"]
		contact.last_name = person["last_name"] if person["first_name"] else ""
		contact.salutation = _salutation(person["title"])
		contact.designation = person["job_title"][:140]
		contact.company_name = company

	known_emails = {normalize_email(e.email_id) for e in contact.email_ids}
	for email in person["emails"]:
		if email not in known_emails:
			contact.append("email_ids", {"email_id": email, "is_primary": 0 if contact.email_ids else 1})
			known_emails.add(email)

	known_phones = {normalize_phone(p.phone, region) or p.phone for p in contact.phone_nos}
	numbers = [(p, False) for p in person["phones"]]
	if person["mobile"]:
		numbers.append((person["mobile"], True))
	for raw, is_mobile in numbers:
		number = storable_phone(raw, region)
		if not number:
			person["rejected_phones"].append(raw)
			continue
		key = normalize_phone(number, region) or number
		if key in known_phones:
			continue
		known_phones.add(key)
		has_primary_phone = any(p.is_primary_phone for p in contact.phone_nos)
		has_primary_mobile = any(p.is_primary_mobile_no for p in contact.phone_nos)
		contact.append(
			"phone_nos",
			{
				"phone": number,
				"is_primary_mobile_no": 1 if is_mobile and not has_primary_mobile else 0,
				"is_primary_phone": 1 if not is_mobile and not has_primary_phone else 0,
			},
		)

	if not any(l.link_doctype == org_doctype and l.link_name == org_name for l in contact.links):
		contact.append("links", {"link_doctype": org_doctype, "link_name": org_name})

	contact.save() if not contact.is_new() else contact.insert()
	return contact.name


def _create_address(addr: dict, title: str, org_doctype: str, org_name: str) -> str | None:
	"""ERPNext needs street, city and country; without them no address is created."""
	street = (addr.get("street") or "").strip()
	city = (addr.get("city") or "").strip()
	country = _country(addr.get("country"))
	if not (street and city and country):
		return None

	# Same address already linked to the organization?
	for name in frappe.get_all(
		"Dynamic Link",
		filters={"parenttype": "Address", "link_doctype": org_doctype, "link_name": org_name},
		pluck="parent",
	):
		a = frappe.db.get_value("Address", name, ["address_line1", "city"], as_dict=True)
		if a and a.address_line1.strip().lower() == street.lower() and (a.city or "").strip().lower() == city.lower():
			return name

	address = frappe.get_doc(
		{
			"doctype": "Address",
			"address_title": title[:140],
			"address_type": "Office",
			"address_line1": street[:240],
			"city": city,
			"state": (addr.get("state") or "").strip(),
			"pincode": (addr.get("postal_code") or "").strip(),
			"country": country,
			"links": [{"link_doctype": org_doctype, "link_name": org_name}],
		}
	)
	address.insert()
	return address.name


def _create_activity(capture, data: dict, org_doctype: str, org_name: str, contact: str, title: str):
	is_fair = capture.source == SOURCE_TRADE_FAIR
	place = capture.trade_fair or capture.occasion
	subject = (data.get("subject") or "").strip()
	if not subject:
		subject = (
			_("Conversation at {0}").format(place) if place else _("Conversation with {0}").format(title)
		)
	activity = frappe.new_doc(ACTIVITY)
	activity.activity_type = ACTIVITY_TRADE_FAIR if is_fair else "Meeting"
	activity.activity_date = (capture.captured_at and str(capture.captured_at)[:10]) or None
	activity.subject = subject[:140]
	activity.details = data.get("details") or ""
	activity.reference_doctype = org_doctype
	activity.reference_name = org_name
	activity.contact = contact
	activity.trade_fair = capture.trade_fair
	activity.capture = capture.name
	activity.insert()

	updates = {}
	for field in FILE_FIELDS:
		if capture.get(field):
			updates[field] = _copy_file(capture.get(field), ACTIVITY, activity.name, field)
	if updates:
		activity.db_set(updates)
	return activity


def _copy_file(file_url: str, doctype: str, name: str, field: str) -> str:
	"""Attach an existing (private) file to another document without copying the content."""
	source = frappe.get_doc("File", {"file_url": file_url})
	copy = frappe.get_doc(
		{
			"doctype": "File",
			"file_url": source.file_url,
			"file_name": source.file_name,
			"is_private": source.is_private,
			"attached_to_doctype": doctype,
			"attached_to_name": name,
			"attached_to_field": field,
		}
	)
	copy.insert(ignore_permissions=True)
	return copy.file_url
