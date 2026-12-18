from frappe.tests import UnitTestCase

from scm_crm.utils.normalize import (
	company_similarity,
	companies_match,
	email_domain,
	normalize_company,
	normalize_email,
	normalize_phone,
	website_domain,
)


class TestNormalize(UnitTestCase):
	def test_email(self):
		self.assertEqual(normalize_email("  Max.Muster@Example.COM "), "max.muster@example.com")
		self.assertEqual(email_domain("a@Speedcare.de"), "speedcare.de")
		self.assertEqual(email_domain("someone@gmail.com"), "")  # free-mail says nothing
		self.assertEqual(email_domain("no-at-sign"), "")

	def test_website_domain(self):
		self.assertEqual(website_domain("https://www.Example.com/en/contact"), "example.com")
		self.assertEqual(website_domain("example.ae"), "example.ae")
		self.assertEqual(website_domain(""), "")

	def test_phone_e164(self):
		self.assertEqual(normalize_phone("+49 (0)211 123456-7"), "+492111234567")
		self.assertEqual(normalize_phone("0049 211 1234567"), "+492111234567")
		self.assertEqual(normalize_phone("0211 1234567", "DE"), "+492111234567")
		self.assertEqual(normalize_phone("+971 50 123 4567"), "+971501234567")
		self.assertEqual(normalize_phone("050 123 4567", "AE"), "+971501234567")
		self.assertEqual(normalize_phone("abc"), "")
		self.assertEqual(normalize_phone(""), "")

	def test_company_legal_forms(self):
		self.assertEqual(normalize_company("Speed Care Mineral GmbH"), "speed care mineral")
		self.assertEqual(normalize_company("Al Noor Medical Equipment Trading L.L.C."), "al noor medical equipment trading")
		self.assertEqual(normalize_company("Gulf Health FZ-LLC"), "gulf health")
		self.assertEqual(normalize_company("Müller GmbH & Co. KG"), "muller")
		self.assertEqual(normalize_company("The Medical Company Ltd."), "medical")
		self.assertEqual(normalize_company("ACME Inc."), "acme")

	def test_company_match(self):
		self.assertTrue(companies_match("Al Noor Medical LLC", "AL-NOOR MEDICAL L.L.C"))
		self.assertTrue(companies_match("Speed Care Mineral GmbH", "SpeedCare Mineral"))
		self.assertTrue(companies_match("Medical Supplies Dubai FZE", "Medical Supplies Dubai"))
		self.assertFalse(companies_match("Al Noor Medical", "Al Amal Medical"))
		self.assertFalse(companies_match("Siemens Healthineers", "Siemens Energy"))
		self.assertEqual(company_similarity("", "x"), 0)
