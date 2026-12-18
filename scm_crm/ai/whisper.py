"""Client for the internal transcription service.

The service speaks the OpenAI-compatible API (POST /v1/audio/transcriptions), as offered by
speaches (faster-whisper). It runs only in the internal Docker network.
"""

import requests
from frappe import _

from scm_crm.crm.constants import SETTINGS

TIMEOUT_SECONDS = 900  # CPU transcription of a long note can take minutes


class TranscriptionError(Exception):
	pass


def transcribe(audio: bytes, filename: str, content_type: str | None = None) -> dict:
	"""Return {"text": str, "language": str} for an audio file (webm, mp4/m4a, ogg, wav ...)."""
	import frappe

	settings = frappe.get_cached_doc(SETTINGS)
	base = (settings.whisper_url or "").rstrip("/")
	if not base:
		raise TranscriptionError(_("No Whisper URL is set in SCM CRM Settings."))

	try:
		response = requests.post(
			f"{base}/v1/audio/transcriptions",
			files={"file": (filename, audio, content_type or "application/octet-stream")},
			data={
				"model": settings.whisper_model or "Systran/faster-whisper-small",
				"response_format": "verbose_json",
				# no "language": detected automatically (German or English)
			},
			timeout=TIMEOUT_SECONDS,
		)
	except requests.RequestException as e:
		raise TranscriptionError(_("The transcription service could not be reached: {0}").format(e)) from e

	if response.status_code != 200:
		raise TranscriptionError(
			_("The transcription service returned error {0}: {1}").format(
				response.status_code, response.text[:300]
			)
		)
	data = response.json()
	return {"text": (data.get("text") or "").strip(), "language": data.get("language") or ""}
