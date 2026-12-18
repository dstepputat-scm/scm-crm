"""Calls to the Claude API (Anthropic Messages API).

API key, model and effort come from "SCM CRM Settings". Every call returns plain dicts;
callers do not need to know about the SDK.
"""

import base64
import json

import frappe
from frappe import _

from scm_crm.ai.prompts import (
	CARD_SCHEMA,
	CARD_SYSTEM_PROMPT,
	CARD_USER_PROMPT,
	NOTE_SCHEMA,
	NOTE_SYSTEM_PROMPT,
)

# Models that accept the server-side refusal fallback ("fallbacks": "default").
# If a request is declined by a safety classifier, the API re-runs it on a fallback model
# inside the same call instead of returning nothing.
FALLBACK_MODELS_PREFIXES = ("claude-opus-5-5", "claude-opus-5", "claude-sonnet-5-5", "claude-fable-5")
FALLBACK_BETA = "server-side-fallback-2026-07-01"


class ClaudeError(Exception):
	"""Raised when the API call fails or returns no usable answer."""


def _settings():
	return frappe.get_cached_doc("SCM CRM Settings")


def _client():
	import anthropic

	settings = _settings()
	api_key = settings.get_password("anthropic_api_key", raise_exception=False)
	if not api_key:
		raise ClaudeError(_("No Anthropic API key is set in SCM CRM Settings."))
	return anthropic.Anthropic(api_key=api_key, timeout=120, max_retries=2)


def _structured_call(system: str, content: list, schema: dict, model: str, effort: str) -> tuple[dict, dict]:
	"""Send one request with a strict JSON schema; return (parsed JSON, usage info)."""
	import anthropic

	client = _client()
	kwargs = dict(
		model=model,
		max_tokens=8000,
		system=system,
		messages=[{"role": "user", "content": content}],
		output_config={"effort": effort, "format": {"type": "json_schema", "schema": schema}},
	)
	try:
		if model.startswith(FALLBACK_MODELS_PREFIXES):
			response = client.beta.messages.create(betas=[FALLBACK_BETA], fallbacks="default", **kwargs)
		else:
			response = client.messages.create(**kwargs)
	except anthropic.AuthenticationError as e:
		raise ClaudeError(_("The Anthropic API key was rejected.")) from e
	except anthropic.RateLimitError as e:
		raise ClaudeError(_("Rate limit of the Anthropic API reached. Please try again shortly.")) from e
	except anthropic.APIStatusError as e:
		raise ClaudeError(_("Anthropic API error {0}: {1}").format(e.status_code, e.message)) from e
	except anthropic.APIConnectionError as e:
		raise ClaudeError(_("The Anthropic API could not be reached.")) from e

	if response.stop_reason == "refusal":
		raise ClaudeError(_("The request was declined by the model."))
	if response.stop_reason == "max_tokens":
		raise ClaudeError(_("The answer of the model was cut off."))

	text = next((b.text for b in response.content if b.type == "text"), "")
	try:
		data = json.loads(text)
	except ValueError as e:
		raise ClaudeError(_("The model returned no valid JSON.")) from e

	usage = {
		"model": getattr(response, "model", model),
		"input_tokens": response.usage.input_tokens,
		"output_tokens": response.usage.output_tokens,
	}
	return data, usage


def _image_block(data: bytes, media_type: str = "image/jpeg") -> dict:
	return {
		"type": "image",
		"source": {
			"type": "base64",
			"media_type": media_type,
			"data": base64.standard_b64encode(data).decode("ascii"),
		},
	}


def extract_business_card(front: bytes, back: bytes | None = None, media_type: str = "image/jpeg") -> dict:
	"""Read one business card (front, optional back). Returns the fields of CARD_SCHEMA plus "_usage"."""
	settings = _settings()
	content = [_image_block(front, media_type)]
	if back:
		content.append(_image_block(back, media_type))
	content.append({"type": "text", "text": CARD_USER_PROMPT})

	data, usage = _structured_call(
		CARD_SYSTEM_PROMPT,
		content,
		CARD_SCHEMA,
		model=settings.card_model or "claude-opus-5-5",
		effort=settings.card_effort or "medium",
	)
	data = clean_card_data(data)
	data["_usage"] = usage
	return data


def summarize_voice_note(transcript: str) -> dict:
	"""Summarise a voice-note transcript. Returns {"summary": str, "tasks": [...], "_usage": {...}}."""
	settings = _settings()
	data, usage = _structured_call(
		NOTE_SYSTEM_PROMPT,
		[{"type": "text", "text": f"<transcript>\n{transcript}\n</transcript>"}],
		NOTE_SCHEMA,
		model=settings.note_model or settings.card_model or "claude-opus-5-5",
		effort=settings.note_effort or "low",
	)
	data["tasks"] = [
		{"description": (t.get("description") or "").strip(), "due_in_days": max(int(t.get("due_in_days") or 0), 0)}
		for t in data.get("tasks") or []
		if (t.get("description") or "").strip()
	]
	data["_usage"] = usage
	return data


def clean_card_data(data: dict) -> dict:
	"""Trim strings, de-duplicate lists and normalise e-mail/country/website formats."""
	out = {}
	for key in CARD_SCHEMA["properties"]:
		value = data.get(key)
		if isinstance(value, list):
			seen, items = set(), []
			for item in value:
				item = (item or "").strip()
				if item and item.lower() not in seen:
					seen.add(item.lower())
					items.append(item)
			out[key] = items
		else:
			out[key] = (value or "").strip() if isinstance(value, str) else ""

	out["emails"] = [e.lower() for e in out["emails"] if "@" in e]
	out["country_code"] = out["country_code"].upper()[:2] if len(out["country_code"]) >= 2 else ""
	out["card_language"] = out["card_language"].lower()[:2]
	for prefix in ("https://", "http://"):
		if out["website"].lower().startswith(prefix):
			out["website"] = out["website"][len(prefix):]
	out["website"] = out["website"].rstrip("/")
	# The mobile number must not appear twice.
	if out["mobile"]:
		out["phones"] = [p for p in out["phones"] if p != out["mobile"]]
	return out
