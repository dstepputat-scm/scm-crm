"""Normalisation helpers for duplicate detection.

Pure functions without database access, so they can be unit-tested in isolation.
"""

import re

import phonenumbers
from rapidfuzz import fuzz
from unidecode import unidecode

# Legal-form suffixes and filler words that do not distinguish companies.
# Compared after lower-casing, transliteration and removal of punctuation.
LEGAL_FORMS = {
	# German-speaking
	"gmbh", "mbh", "ag", "kg", "ohg", "gbr", "ug", "eg", "ev", "e v", "kgaa", "se",
	"gmbh co kg", "co kg", "haftungsbeschrankt",
	# English-speaking
	"ltd", "limited", "llc", "l l c", "inc", "incorporated", "corp", "corporation",
	"co", "company", "plc", "llp", "lp", "pty", "pvt", "pte", "private",
	# Middle East / Gulf
	"fze", "fzco", "fzc", "fz llc", "fz", "est", "establishment", "wll", "w l l",
	"spc", "saoc", "saog", "psc", "pjsc", "jsc",
	# Romance / Benelux / others
	"sa", "sas", "sarl", "srl", "spa", "sl", "slu", "bv", "nv", "sprl", "oy", "ab",
	"as", "aps", "kft", "zrt", "sro", "s r o", "doo", "d o o", "sp z o o", "spzoo",
	"ltda", "cia", "sac", "sae", "as", "a s",
	# Generic
	"group", "holding", "the",
}

# Free-mail providers: a shared domain says nothing about the company.
FREEMAIL_DOMAINS = {
	"gmail.com", "googlemail.com", "outlook.com", "hotmail.com", "hotmail.de", "live.com",
	"live.de", "msn.com", "yahoo.com", "yahoo.de", "yahoo.co.uk", "ymail.com", "icloud.com",
	"me.com", "mac.com", "aol.com", "gmx.de", "gmx.net", "gmx.at", "gmx.ch", "web.de",
	"t-online.de", "freenet.de", "posteo.de", "mailbox.org", "protonmail.com", "proton.me",
	"mail.ru", "yandex.ru", "yandex.com", "qq.com", "163.com", "126.com", "rediffmail.com",
	"zoho.com",
}

COMPANY_MATCH_THRESHOLD = 88


def normalize_email(email: str | None) -> str:
	return (email or "").strip().lower()


def email_domain(email: str | None) -> str:
	"""Return the domain of an e-mail address, or "" for free-mail and invalid addresses."""
	email = normalize_email(email)
	if "@" not in email:
		return ""
	domain = email.rsplit("@", 1)[1].strip(". ")
	return "" if domain in FREEMAIL_DOMAINS else domain


def website_domain(url: str | None) -> str:
	"""Return the registrable-ish host of a website ("https://www.foo.com/x" -> "foo.com")."""
	url = (url or "").strip().lower()
	if not url:
		return ""
	url = re.sub(r"^[a-z]+://", "", url)
	host = url.split("/", 1)[0].split("?", 1)[0].split(":", 1)[0]
	if host.startswith("www."):
		host = host[4:]
	return host.strip(".")


def normalize_website(url: str | None) -> str:
	"""Add "https://" if a website was entered without scheme ("www.foo.com" -> "https://www.foo.com")."""
	url = (url or "").strip()
	if url and not re.match(r"^[a-z][a-z0-9+.-]*://", url, re.I):
		url = "https://" + url
	return url


def normalize_phone(phone: str | None, default_country: str | None = None) -> str:
	"""Return the phone number in E.164 format, or "" if it cannot be parsed.

	default_country is an ISO 3166-1 alpha-2 code used for numbers without a
	country prefix (e.g. "DE" for "0211 123456").
	"""
	phone = (phone or "").strip()
	if not phone:
		return ""
	phone = re.sub(r"^00", "+", phone)
	region = (default_country or "").upper() or None
	try:
		parsed = phonenumbers.parse(phone, region)
	except phonenumbers.NumberParseException:
		return ""
	if not phonenumbers.is_possible_number(parsed):
		return ""
	return phonenumbers.format_number(parsed, phonenumbers.PhoneNumberFormat.E164)


def phone_digits_tail(phone: str | None, length: int = 8) -> str:
	"""Last digits of a number; used as a cheap SQL pre-filter before exact comparison."""
	digits = re.sub(r"\D", "", phone or "")
	return digits[-length:] if len(digits) >= length else ""


def normalize_company(name: str | None) -> str:
	"""Reduce a company name to its distinguishing core.

	"Al Noor Medical Equipment Trading L.L.C." -> "al noor medical equipment trading"
	"SpeedCare Mineral GmbH" -> "speedcare mineral"
	"""
	text = unidecode(name or "").lower()
	text = text.replace("&", " ")
	text = re.sub(r"[^\w\s]", " ", text)  # punctuation -> space ("L.L.C." -> "l l c")
	text = re.sub(r"\s+", " ", text).strip()
	if not text:
		return ""

	# Strip legal forms at the end (repeatedly: "xyz co kg", "xyz gmbh co kg").
	# Multi-word forms first so "l l c" is removed as a whole.
	forms = sorted(LEGAL_FORMS, key=lambda f: -len(f))
	changed = True
	while changed:
		changed = False
		for form in forms:
			if text == form:
				break
			if text.endswith(" " + form):
				text = text[: -len(form) - 1].strip()
				changed = True
				break
	# Leading "the" / "al-" style articles stay; only "the" is dropped.
	if text.startswith("the "):
		text = text[4:]
	return text


def company_similarity(a: str | None, b: str | None) -> int:
	"""Similarity 0-100 of two company names after normalisation."""
	na, nb = normalize_company(a), normalize_company(b)
	if not na or not nb:
		return 0
	if na == nb:
		return 100
	# token_sort handles word order ("Medical Al Noor"), ratio handles typos.
	return int(max(fuzz.ratio(na, nb), fuzz.token_sort_ratio(na, nb)))


def companies_match(a: str | None, b: str | None, threshold: int = COMPANY_MATCH_THRESHOLD) -> bool:
	return company_similarity(a, b) >= threshold
