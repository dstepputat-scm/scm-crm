"""Background processing of voice notes: transcription, summary, suggested tasks."""

import os

import frappe
from frappe import _
from frappe.utils import add_days, today

from scm_crm.ai.claude import ClaudeError, summarize_voice_note
from scm_crm.ai.whisper import TranscriptionError, transcribe
from scm_crm.crm.constants import ACTIVITY, SETTINGS


def enqueue_voice_note(activity: str) -> None:
	frappe.db.set_value(ACTIVITY, activity, {"processing_status": "Queued", "processing_error": None})
	frappe.enqueue(
		"scm_crm.ai.voice.process_voice_note",
		queue="long",
		timeout=1800,
		enqueue_after_commit=True,
		job_id=f"scm_voice_{activity}",
		deduplicate=True,
		activity=activity,
	)


def read_file(file_url: str) -> tuple[bytes, str, str]:
	"""Content, file name and MIME type of an attached file."""
	file_doc = frappe.get_doc("File", {"file_url": file_url})
	content = file_doc.get_content()
	if isinstance(content, str):
		content = content.encode()
	return content, file_doc.file_name, _mime_type(file_doc.file_name)


def _mime_type(filename: str) -> str:
	ext = os.path.splitext(filename or "")[1].lower()
	return {
		".webm": "audio/webm",
		".mp4": "audio/mp4",
		".m4a": "audio/mp4",
		".ogg": "audio/ogg",
		".wav": "audio/wav",
		".mp3": "audio/mpeg",
		".jpg": "image/jpeg",
		".jpeg": "image/jpeg",
		".png": "image/png",
		".webp": "image/webp",
	}.get(ext, "application/octet-stream")


def process_voice_note(activity: str) -> None:
	doc = frappe.get_doc(ACTIVITY, activity)
	if not doc.audio:
		return
	try:
		_set_status(doc, "Transcribing")
		if not doc.transcript:
			content, filename, mime = read_file(doc.audio)
			doc.transcript = transcribe(content, filename, mime)["text"]
			doc.db_set("transcript", doc.transcript, update_modified=False)
			frappe.db.commit()

		if not doc.transcript:
			_set_status(doc, "Done")
			return

		_set_status(doc, "Summarizing")
		result = summarize_voice_note(doc.transcript)
		doc.reload()
		doc.summary = result["summary"]
		default_days = frappe.db.get_single_value(SETTINGS, "default_follow_up_days") or 7
		existing = {(r.description or "").strip().lower() for r in doc.suggestions}
		for task in result["tasks"]:
			if task["description"].lower() in existing:
				continue
			doc.append(
				"suggestions",
				{
					"description": task["description"][:140],
					"due_date": add_days(today(), task["due_in_days"] or default_days),
					"status": "Open",
				},
			)
		doc.processing_status = "Done"
		doc.processing_error = None
		doc.flags.ignore_permissions = True
		doc.save()
		frappe.db.commit()
		_notify(doc)
	except (TranscriptionError, ClaudeError) as e:
		frappe.db.rollback()
		_fail(activity, str(e))
	except Exception:
		frappe.db.rollback()
		_fail(activity, _("Unexpected error, see Error Log."))
		frappe.log_error(title=f"SCM voice note {activity}")


def _set_status(doc, status: str) -> None:
	doc.db_set("processing_status", status, update_modified=False)
	frappe.db.commit()


def _fail(activity: str, message: str) -> None:
	frappe.db.set_value(
		ACTIVITY, activity, {"processing_status": "Failed", "processing_error": message[:1000]},
		update_modified=False,
	)
	frappe.db.commit()


def _notify(doc) -> None:
	"""Let the app of the author refresh the activity."""
	frappe.publish_realtime(
		"scm_activity_updated", {"name": doc.name}, user=doc.owner, after_commit=True
	)
