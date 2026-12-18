"""Prompts and JSON schemas for the Claude API calls.

Kept free of Frappe imports so they can be tested and reviewed on their own.
"""

CARD_SYSTEM_PROMPT = """You read photos of business cards and return the printed contact data as JSON.

Rules:
- Copy what is printed. Do not guess, infer or complete anything that is not on the card.
- Leave a field as an empty string (or an empty list) when the card does not show it.
- One card may have two sides; combine both. If the same item appears twice, return it once.
- Names: first_name and last_name in Latin script. If the card shows the name only in another
  script (e.g. Arabic, Chinese, Cyrillic), transliterate it and put the name as printed into
  name_original. If a Latin spelling is printed, use that one and still fill name_original
  with the other script if present.
- title is an academic or honorific title such as "Dr.", "Prof.", "Eng.", "Dipl.-Ing." -
  not the job position. The job position goes into job_title.
- company: the company name as printed, including its legal form (GmbH, LLC, FZE ...).
- emails: every e-mail address, lower case.
- phones: landline numbers; mobile: the number marked as mobile/cell/handy/WhatsApp, if any.
  Keep the country prefix if printed, written as +<country code> <number>. Do not add a
  prefix that is not printed. Fax numbers are not returned.
- address: only the postal address printed on the card. country_code is the ISO 3166-1
  alpha-2 code of the country in that address; fill it only when the address names the
  country or a city that clearly identifies it (e.g. "Dubai" -> "AE").
- website: as printed, without "http://".
- card_language: ISO 639-1 code of the main language of the card text (e.g. "en", "de", "ar").
"""

CARD_USER_PROMPT = "Extract the contact data from this business card."

CARD_SCHEMA = {
	"type": "object",
	"properties": {
		"first_name": {"type": "string"},
		"last_name": {"type": "string"},
		"name_original": {"type": "string"},
		"title": {"type": "string"},
		"job_title": {"type": "string"},
		"company": {"type": "string"},
		"emails": {"type": "array", "items": {"type": "string"}},
		"phones": {"type": "array", "items": {"type": "string"}},
		"mobile": {"type": "string"},
		"street": {"type": "string"},
		"postal_code": {"type": "string"},
		"city": {"type": "string"},
		"state": {"type": "string"},
		"country_code": {"type": "string"},
		"website": {"type": "string"},
		"card_language": {"type": "string"},
	},
	"required": [
		"first_name", "last_name", "name_original", "title", "job_title", "company", "emails",
		"phones", "mobile", "street", "postal_code", "city", "state", "country_code", "website",
		"card_language",
	],
	"additionalProperties": False,
}

NOTE_SYSTEM_PROMPT = """You help a small German medical-device company (Speed Care Mineral, product SpeedM)
keep track of business contacts. You receive the transcript of a short voice note a colleague
recorded right after talking to a contact, e.g. at a trade fair.

Return JSON with:
- summary: a short German summary (2-5 sentences) of what was discussed, the contact's interest,
  and what was agreed. Write in plain, factual German. Do not add facts that are not in the note.
- tasks: concrete follow-up actions the colleague mentioned or agreed to (e.g. "Muster schicken",
  "Preisliste senden", "Termin im März vereinbaren"), each as a short German imperative phrase in
  description, and due_in_days as the number of days from today if the note names a time
  ("next week" -> 7, "in two weeks" -> 14, "tomorrow" -> 1), otherwise 0. Return an empty list
  if no follow-up is mentioned. Do not invent tasks.

The transcript may be German or English and may contain recognition errors; read it charitably
but do not guess names or numbers that are unclear.
"""

NOTE_SCHEMA = {
	"type": "object",
	"properties": {
		"summary": {"type": "string"},
		"tasks": {
			"type": "array",
			"items": {
				"type": "object",
				"properties": {
					"description": {"type": "string"},
					"due_in_days": {"type": "integer"},
				},
				"required": ["description", "due_in_days"],
				"additionalProperties": False,
			},
		},
	},
	"required": ["summary", "tasks"],
	"additionalProperties": False,
}
