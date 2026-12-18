import json
import uuid
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import add_days, today

from scm_crm.ai.claude import clean_card_data
from scm_crm.crm import capture as capture_service
from scm_crm.crm.constants import ACTIVITY, CAPTURE, PROSPECT
from scm_crm.crm.duplicates import find_duplicates

TEST_USER = "crm-test@example.com"


def _ensure_user():
	if not frappe.db.exists("User", TEST_USER):
		user = frappe.get_doc(
			{"doctype": "User", "email": TEST_USER, "first_name": "Test", "send_welcome_email": 0}
		)
		user.append("roles", {"role": "CRM User"})
		user.insert(ignore_permissions=True)


def _payload(suffix, **overrides):
	digits = str(int(suffix, 16) % 10_000_000).zfill(7)
	payload = {
		"person": {
			"first_name": "Amira",
			"last_name": f"Haddad {suffix}",
			"title": "Dr.",
			"job_title": "Procurement Manager",
			"emails": [f"amira.{suffix}@alnoor-{suffix}.ae"],
			"phones": [f"+971 4 {digits[:3]} {digits[3:]}"],
			"mobile": f"+971 50 {digits[:3]} {digits[3:]}",
		},
		"organization": {"company": f"Al Noor Medical {suffix} LLC", "country": "AE", "website": f"www.alnoor-{suffix}.ae"},
		"address": {"street": "Sheikh Zayed Road 1", "postal_code": "", "city": "Dubai", "country": "AE"},
		"activity": {"details": "Interested in SpeedM for hospitals."},
	}
	payload.update(overrides)
	return payload


class TestCapture(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		_ensure_user()
		if not frappe.db.exists("SCM Messe", "Testmesse"):
			frappe.get_doc({"doctype": "SCM Messe", "fair_name": "Testmesse", "city": "Dubai"}).insert()

	def setUp(self):
		frappe.set_user(TEST_USER)
		self.suffix = uuid.uuid4().hex[:8]

	def tearDown(self):
		frappe.set_user("Administrator")

	def _capture(self, **meta):
		meta = {"source": "Trade Fair", "trade_fair": "Testmesse", **meta}
		return capture_service.create_capture(str(uuid.uuid4()), meta, {})["name"]

	def test_capture_without_card_goes_to_review(self):
		name = self._capture()
		self.assertEqual(frappe.db.get_value(CAPTURE, name, "status"), "To Review")

	def test_upload_is_idempotent(self):
		client_uuid = str(uuid.uuid4())
		first = capture_service.create_capture(client_uuid, {"source": "Other"}, {})
		second = capture_service.create_capture(client_uuid, {"source": "Other"}, {})
		self.assertEqual(first["name"], second["name"])
		self.assertTrue(second["duplicate_upload"])

	def test_save_creates_all_records(self):
		name = self._capture()
		result = capture_service.save_capture(name, _payload(self.suffix))

		self.assertEqual(result["organization"]["doctype"], PROSPECT)
		prospect = frappe.get_doc(PROSPECT, result["organization"]["name"])
		self.assertEqual(prospect.organization_name, f"Al Noor Medical {self.suffix} LLC")
		self.assertEqual(prospect.status, "New")
		self.assertEqual(prospect.account_manager, TEST_USER)
		self.assertEqual(prospect.country, "United Arab Emirates")
		self.assertEqual(prospect.trade_fair, "Testmesse")
		self.assertEqual(prospect.email_domain, f"alnoor-{self.suffix}.ae")
		self.assertEqual(str(prospect.last_activity), today())

		contact = frappe.get_doc("Contact", result["contact"])
		self.assertEqual(contact.first_name, "Amira")
		self.assertEqual(contact.designation, "Procurement Manager")
		self.assertEqual(len(contact.email_ids), 1)
		self.assertEqual(len(contact.phone_nos), 2)
		self.assertTrue(any(p.is_primary_mobile_no for p in contact.phone_nos))
		self.assertEqual([(l.link_doctype, l.link_name) for l in contact.links], [(PROSPECT, prospect.name)])

		address = frappe.get_doc("Address", result["address"])
		self.assertEqual(address.city, "Dubai")

		activity = frappe.get_doc(ACTIVITY, result["activity"])
		self.assertEqual(activity.activity_type, "Trade Fair Conversation")
		self.assertEqual(activity.reference_name, prospect.name)
		self.assertEqual(activity.contact, contact.name)
		self.assertIn("Testmesse", activity.subject)

		self.assertEqual(frappe.db.get_value(CAPTURE, name, "status"), "Saved")
		# saving twice must not create anything new
		self.assertEqual(capture_service.save_capture(name, _payload(self.suffix))["activity"], activity.name)

	def test_minimum_data(self):
		name = self._capture()
		payload = _payload(self.suffix)
		payload["person"].update(first_name="", last_name="")
		self.assertRaises(frappe.ValidationError, capture_service.save_capture, name, payload)

		payload = _payload(self.suffix)
		payload["organization"]["company"] = ""
		payload["person"]["emails"] = []
		self.assertRaises(frappe.ValidationError, capture_service.save_capture, name, payload)

		# name + e-mail without company is enough (person name becomes the organization)
		payload = _payload(self.suffix)
		payload["organization"]["company"] = ""
		result = capture_service.save_capture(name, payload)
		self.assertEqual(
			frappe.db.get_value(PROSPECT, result["organization"]["name"], "organization_name"),
			f"Amira Haddad {self.suffix}",
		)

	def test_duplicates_and_attach_to_existing(self):
		first = capture_service.save_capture(self._capture(), _payload(self.suffix))
		payload = _payload(self.suffix)

		dupes = find_duplicates(
			company=f"AL-NOOR MEDICAL {self.suffix} L.L.C.",
			emails=[payload["person"]["emails"][0].upper()],
			phones=[payload["person"]["mobile"].replace(" ", "")],
		)
		org_names = [o["name"] for o in dupes["organizations"]]
		self.assertEqual(org_names[0], first["organization"]["name"])
		self.assertEqual(dupes["persons"][0]["name"], first["contact"])
		self.assertIn("email", dupes["persons"][0]["reasons"])
		self.assertIn("phone", dupes["persons"][0]["reasons"])

		# domain alone finds the organization as well
		by_domain = find_duplicates(emails=[f"someone@alnoor-{self.suffix}.ae"])
		self.assertIn(first["organization"]["name"], [o["name"] for o in by_domain["organizations"]])

		# attach second conversation to the existing organization and person
		payload["person"]["emails"].append(f"second.{self.suffix}@example.org")
		payload["attach_to"] = {"organization": first["organization"], "contact": first["contact"]}
		second = capture_service.save_capture(self._capture(), payload)
		self.assertEqual(second["organization"], first["organization"])
		self.assertEqual(second["contact"], first["contact"])
		contact = frappe.get_doc("Contact", first["contact"])
		self.assertEqual(len(contact.email_ids), 2)  # new address added, old one not duplicated
		self.assertEqual(len(contact.phone_nos), 2)
		self.assertEqual(
			frappe.db.count(PROSPECT, {"organization_name": f"Al Noor Medical {self.suffix} LLC"}), 1
		)

	def test_unusable_phone_goes_to_activity(self):
		payload = _payload(self.suffix)
		payload["person"]["phones"].append("Tel. ask reception")
		result = capture_service.save_capture(self._capture(), payload)
		self.assertEqual(len(frappe.get_doc("Contact", result["contact"]).phone_nos), 2)
		self.assertIn("ask reception", frappe.db.get_value(ACTIVITY, result["activity"], "details"))

	def test_free_mail_is_no_domain_match(self):
		payload = _payload(self.suffix)
		payload["person"]["emails"] = [f"amira.{self.suffix}@gmail.com"]
		capture_service.save_capture(self._capture(), payload)
		dupes = find_duplicates(emails=[f"other.{self.suffix}@gmail.com"])
		self.assertEqual(dupes["persons"], [])

	def test_recognition_fills_card_data(self):
		name = self._capture()
		capture = frappe.get_doc(CAPTURE, name)
		capture.db_set("card_front", "/private/files/fake.jpg")
		fake = {"first_name": "Amira", "company": "Al Noor", "emails": ["a@b.ae"], "_usage": {"input_tokens": 1}}
		with (
			patch("scm_crm.crm.capture.read_file", return_value=(b"x", "fake.jpg", "image/jpeg")),
			patch("scm_crm.crm.capture.extract_business_card", return_value=fake),
			patch("frappe.db.commit"),
		):
			capture_service.recognize(name)
		capture.reload()
		self.assertEqual(capture.status, "To Review")
		self.assertEqual(json.loads(capture.card_data)["first_name"], "Amira")


class TestRules(IntegrationTestCase):
	def setUp(self):
		_ensure_user()
		self.suffix = uuid.uuid4().hex[:8]

	def _prospect(self, **kw):
		return frappe.get_doc({"doctype": PROSPECT, "organization_name": f"Rules {self.suffix}", **kw}).insert()

	def test_status_requires_fields(self):
		p = self._prospect()
		p.status = "In Contact"
		self.assertRaises(frappe.ValidationError, p.save)
		p.reload()
		p.status = "In Contact"
		p.update({"org_type": "Commercial", "country": "Germany", "account_manager": TEST_USER, "source": "Website"})
		p.save()

	def test_dormant_needs_reason(self):
		p = self._prospect()
		p.status = "Dormant"
		p.update({"org_type": "Commercial", "country": "Germany", "account_manager": TEST_USER, "source": "Website"})
		self.assertRaises(frappe.ValidationError, p.save)
		p.reload()
		p.status = "Dormant"
		p.update({"org_type": "Commercial", "country": "Germany", "account_manager": TEST_USER, "source": "Website"})
		p.dormant_reason = "Kein Bedarf"
		p.save()

	def test_activity_needs_reference_and_derives_org(self):
		self.assertRaises(
			frappe.ValidationError,
			frappe.get_doc({"doctype": ACTIVITY, "activity_type": "Note", "subject": "x"}).insert,
		)
		p = self._prospect()
		contact = frappe.get_doc(
			{"doctype": "Contact", "first_name": "Max", "links": [{"link_doctype": PROSPECT, "link_name": p.name}]}
		).insert()
		act = frappe.get_doc(
			{"doctype": ACTIVITY, "activity_type": "Call", "subject": "Anruf", "contact": contact.name,
			 "activity_date": add_days(today(), -3)}
		).insert()
		self.assertEqual((act.reference_doctype, act.reference_name), (PROSPECT, p.name))
		self.assertEqual(str(frappe.db.get_value(PROSPECT, p.name, "last_activity")), add_days(today(), -3))

	def test_todo_sets_next_follow_up(self):
		p = self._prospect()
		frappe.get_doc({"doctype": "ToDo", "description": "Muster schicken", "allocated_to": TEST_USER,
		                "date": add_days(today(), 5), "reference_type": PROSPECT, "reference_name": p.name}).insert()
		todo2 = frappe.get_doc({"doctype": "ToDo", "description": "Anrufen", "allocated_to": TEST_USER,
		                        "date": add_days(today(), 2), "reference_type": PROSPECT, "reference_name": p.name}).insert()
		self.assertEqual(str(frappe.db.get_value(PROSPECT, p.name, "next_follow_up")), add_days(today(), 2))
		todo2.status = "Closed"
		todo2.save()
		self.assertEqual(str(frappe.db.get_value(PROSPECT, p.name, "next_follow_up")), add_days(today(), 5))

	def test_accept_suggestion_creates_todo(self):
		p = self._prospect()
		act = frappe.get_doc({"doctype": ACTIVITY, "activity_type": "Note", "subject": "Notiz",
		                      "reference_doctype": PROSPECT, "reference_name": p.name,
		                      "suggestions": [{"description": "Preisliste senden", "due_date": add_days(today(), 7)}]}).insert()
		todo = act.accept_suggestion(act.suggestions[0].name)
		self.assertEqual(frappe.db.get_value("ToDo", todo, "reference_name"), p.name)
		act.reload()
		self.assertEqual(act.suggestions[0].status, "Accepted")
		self.assertEqual(act.accept_suggestion(act.suggestions[0].name), todo)  # idempotent


class TestCardData(IntegrationTestCase):
	def test_clean_card_data(self):
		data = clean_card_data(
			{
				"first_name": " Amira ",
				"emails": ["Amira@AlNoor.AE", "amira@alnoor.ae", "not-an-email"],
				"phones": ["+971 4 555 1234", "+971 50 777 1234"],
				"mobile": "+971 50 777 1234",
				"country_code": "ae",
				"website": "https://www.alnoor.ae/",
				"card_language": "EN",
				"unexpected": "ignored",
			}
		)
		self.assertEqual(data["first_name"], "Amira")
		self.assertEqual(data["emails"], ["amira@alnoor.ae"])
		self.assertEqual(data["phones"], ["+971 4 555 1234"])
		self.assertEqual(data["country_code"], "AE")
		self.assertEqual(data["website"], "www.alnoor.ae")
		self.assertEqual(data["card_language"], "en")
		self.assertEqual(data["last_name"], "")
		self.assertNotIn("unexpected", data)
