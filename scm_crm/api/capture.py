"""Whitelisted endpoints of the quick capture."""

import json

import frappe
from frappe import _

from scm_crm.api.access import check_app_permission
from scm_crm.crm import capture as capture_service
from scm_crm.crm.constants import CAPTURE, TRADE_FAIR
from scm_crm.crm.duplicates import find_duplicates


def _json(value):
	if isinstance(value, str):
		return json.loads(value) if value else {}
	return value or {}


@frappe.whitelist(methods=["POST"])
def submit(client_uuid: str, meta: str | dict | None = None):
	"""Upload a capture as multipart/form-data (files: card_front, card_back, audio)."""
	check_app_permission()
	files = {}
	for field in capture_service.FILE_FIELDS:
		upload = frappe.request.files.get(field) if frappe.request and frappe.request.files else None
		if upload:
			files[field] = (upload.filename or f"{field}.bin", upload.stream.read())
	return capture_service.create_capture(client_uuid, _json(meta), files)


@frappe.whitelist()
def get(name: str):
	check_app_permission()
	doc = _own_capture(name)
	return {
		"name": doc.name,
		"status": doc.status,
		"error": doc.error,
		"source": doc.source,
		"trade_fair": doc.trade_fair,
		"occasion": doc.occasion,
		"captured_at": doc.captured_at,
		"card_front": doc.card_front,
		"card_back": doc.card_back,
		"audio": doc.audio,
		"form_data": _json(doc.form_data),
		"card_data": _json(doc.card_data),
		"result": {
			"organization": {"doctype": doc.result_doctype, "name": doc.result_name},
			"contact": doc.result_contact,
			"activity": doc.result_activity,
		},
	}


@frappe.whitelist()
def list_open():
	"""Captures of the current user that still need attention ("Zu prüfen")."""
	check_app_permission()
	return frappe.get_all(
		CAPTURE,
		filters={"captured_by": frappe.session.user, "status": ["in", ["Pending", "Recognizing", "To Review", "Failed"]]},
		fields=["name", "status", "captured_at", "trade_fair", "occasion", "card_front", "card_data", "error"],
		order_by="captured_at desc",
		limit=200,
	)


@frappe.whitelist(methods=["POST"])
def save(name: str, payload: str | dict):
	check_app_permission()
	return capture_service.save_capture(name, _json(payload))


@frappe.whitelist(methods=["POST"])
def discard(name: str):
	check_app_permission()
	doc = _own_capture(name)
	if doc.status != "Saved":
		doc.db_set("status", "Discarded")
	return {"name": doc.name, "status": doc.status}


@frappe.whitelist(methods=["POST"])
def retry_recognition(name: str):
	check_app_permission()
	doc = _own_capture(name)
	if not doc.card_front:
		frappe.throw(_("This capture has no business card photo."))
	capture_service.enqueue_recognition(doc.name)
	return {"name": doc.name, "status": "Recognizing"}


@frappe.whitelist()
def duplicates(
	company: str | None = None,
	emails: str | list | None = None,
	phones: str | list | None = None,
	website: str | None = None,
	country_code: str | None = None,
):
	"""Live duplicate check for the review screen."""
	check_app_permission()

	def as_list(v):
		if isinstance(v, str):
			v = json.loads(v) if v.strip().startswith("[") else [v]
		return [x for x in (v or []) if x]

	return find_duplicates(
		company=company,
		emails=as_list(emails),
		phones=as_list(phones),
		website=website,
		country_code=country_code,
	)


@frappe.whitelist()
def trade_fairs():
	"""Trade fairs for the source selection, current and upcoming first."""
	check_app_permission()
	return frappe.get_all(
		TRADE_FAIR,
		fields=["name", "fair_name", "city", "country", "from_date", "to_date"],
		order_by="from_date desc",
		limit=50,
	)


def _own_capture(name: str):
	doc = frappe.get_doc(CAPTURE, name)
	if doc.captured_by != frappe.session.user and "System Manager" not in frappe.get_roles():
		frappe.throw(_("This capture belongs to another user."), frappe.PermissionError)
	return doc
