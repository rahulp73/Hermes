from __future__ import annotations

import json
import os
import re
from datetime import UTC, datetime
from difflib import unified_diff
from email.header import decode_header, make_header
from pathlib import Path
from typing import Any

from bs4 import BeautifulSoup
from crewai import LLM
from crewai.memory.storage.rag_storage import RAGStorage
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build

from hermes.draft_history import (
    DEFAULT_VECTOR_DB_PATH,
    extract_email_address,
    get_embedder_config,
)


PROJECT_ROOT = Path(__file__).resolve().parents[2]
DRAFT_REGISTRY_PATH = PROJECT_ROOT / "knowledge" / "draft_learning_registry.json"
EMAIL_EDIT_LEARNING_TYPE = "email_edit_learning"
NO_EDIT_LEARNING_CONTEXT = (
    "No learned edit preferences were found for this sender or subject."
)


def normalize_subject(subject: str) -> str:
    cleaned = (subject or "").strip().lower()
    while True:
        updated = re.sub(r"^(re|fw|fwd)\s*:\s*", "", cleaned, count=1)
        if updated == cleaned:
            break
        cleaned = updated.strip()
    cleaned = re.sub(r"\s+", " ", cleaned)
    return cleaned


def normalize_body_for_comparison(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").strip()).strip().lower()


def decode_mime_header(value: str) -> str:
    if not value:
        return ""
    try:
        return str(make_header(decode_header(value)))
    except Exception:
        return value


def html_to_text(html_content: str) -> str:
    soup = BeautifulSoup(html_content, "lxml")
    for script in soup(["script", "style"]):
        script.decompose()
    text = soup.get_text()
    lines = (line.strip() for line in text.splitlines())
    chunks = (phrase.strip() for line in lines for phrase in line.split("  "))
    return "\n".join(chunk for chunk in chunks if chunk)


def parse_email_body(payload: dict[str, Any]) -> str:
    body = ""

    if "parts" in payload:
        for part in payload["parts"]:
            mime_type = part.get("mimeType", "")
            data = part.get("body", {}).get("data", "")
            if not data:
                continue
            decoded = _decode_gmail_body(data)
            if mime_type == "text/plain":
                return decoded
            if mime_type == "text/html":
                body = html_to_text(decoded)
    else:
        data = payload.get("body", {}).get("data", "")
        if data:
            content = _decode_gmail_body(data)
            if payload.get("mimeType") == "text/html":
                body = html_to_text(content)
            else:
                body = content

    return body


def extract_reply_content(text: str) -> str:
    lines = (text or "").splitlines()
    cleaned_lines: list[str] = []

    for line in lines:
        stripped = line.strip()
        lower = stripped.lower()

        if lower.startswith("on ") and lower.endswith("wrote:"):
            break
        if lower.startswith("from:") or lower.startswith("subject:"):
            break
        if stripped.startswith(">"):
            break

        cleaned_lines.append(line)

    return "\n".join(cleaned_lines).strip()


def _decode_gmail_body(data: str) -> str:
    import base64

    return base64.urlsafe_b64decode(data).decode("utf-8", errors="ignore")


def _load_json_file(path: Path, default: Any) -> Any:
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return default


def _write_json_file(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=True), encoding="utf-8")


class DraftLearningRegistry:
    def __init__(self, path: Path | None = None) -> None:
        self.path = path or DRAFT_REGISTRY_PATH

    def load(self) -> list[dict[str, Any]]:
        data = _load_json_file(self.path, [])
        return data if isinstance(data, list) else []

    def save(self, records: list[dict[str, Any]]) -> None:
        _write_json_file(self.path, records)

    def register_draft(
        self,
        *,
        draft_id: str,
        thread_id: str,
        sender: str,
        sender_email: str,
        subject: str,
        original_email_id: str,
        draft_body: str,
    ) -> None:
        records = self.load()
        for record in records:
            if record.get("draft_id") == draft_id:
                return

        records.append(
            {
                "draft_id": draft_id,
                "thread_id": thread_id,
                "sender": sender,
                "sender_email": sender_email,
                "subject": subject,
                "subject_key": normalize_subject(subject),
                "original_email_id": original_email_id,
                "draft_body": draft_body,
                "draft_created_at": datetime.now(UTC).isoformat(timespec="seconds"),
                "learning_status": "pending",
                "learning_checked_at": None,
                "sent_message_id": None,
                "learning_summary": None,
            }
        )
        self.save(records)

    def get_pending_records(self, limit: int | None = None) -> list[dict[str, Any]]:
        pending = [
            record for record in self.load() if record.get("learning_status") == "pending"
        ]
        pending.sort(key=lambda record: str(record.get("draft_created_at", "")))
        return pending[:limit] if limit else pending

    def get_matched_sent_message_ids(self) -> set[str]:
        return {
            str(record["sent_message_id"])
            for record in self.load()
            if record.get("sent_message_id")
        }

    def mark_processed(
        self,
        *,
        draft_id: str,
        learning_status: str,
        sent_message_id: str | None = None,
        learning_summary: str | None = None,
    ) -> None:
        records = self.load()
        for record in records:
            if record.get("draft_id") != draft_id:
                continue
            record["learning_status"] = learning_status
            record["learning_checked_at"] = datetime.now(UTC).isoformat(
                timespec="seconds"
            )
            record["sent_message_id"] = sent_message_id
            record["learning_summary"] = learning_summary
            break
        self.save(records)


class EditLearningStore:
    def __init__(
        self,
        path: Path | None = None,
        embedder_config: dict[str, Any] | None = None,
    ) -> None:
        self.path = Path(
            os.getenv("HERMES_VECTOR_DB_PATH", str(path or DEFAULT_VECTOR_DB_PATH))
        )
        self.embedder_config = embedder_config or get_embedder_config()
        self._storage: RAGStorage | None = None

    @property
    def collection_name(self) -> str:
        return f"memory_{EMAIL_EDIT_LEARNING_TYPE}"

    def initialize(self) -> None:
        if self._storage is not None:
            return

        self.path.mkdir(parents=True, exist_ok=True)
        self._storage = RAGStorage(
            type=EMAIL_EDIT_LEARNING_TYPE,
            embedder_config=self.embedder_config,
            path=str(self.path),
        )
        self._storage._get_client().get_or_create_collection(  # noqa: SLF001
            collection_name=self.collection_name
        )

    def save_learning(
        self,
        *,
        sender: str,
        sender_email: str,
        subject: str,
        subject_key: str,
        draft_id: str,
        sent_message_id: str,
        learning_summary: str,
    ) -> None:
        self.initialize()

        document = "\n".join(
            [
                f"Sender: {sender}",
                f"Sender Email: {sender_email}",
                f"Subject: {subject}",
                f"Subject Key: {subject_key or 'Unknown'}",
                "Learned Edit Guidance:",
                learning_summary,
            ]
        )
        metadata = {
            "sender": sender,
            "sender_email": sender_email,
            "subject": subject,
            "subject_key": subject_key,
            "draft_id": draft_id,
            "sent_message_id": sent_message_id,
            "learning_summary": learning_summary,
            "created_at": datetime.now(UTC).isoformat(timespec="seconds"),
        }
        self._storage.save(document, metadata=metadata)

    def list_learnings(self, limit: int = 10, sender_email: str | None = None) -> list[dict[str, Any]]:
        self.initialize()
        collection = self._storage._get_client().get_or_create_collection(
            collection_name=self.collection_name
        )
        
        where_clause = None
        if sender_email:
            where_clause = {"sender_email": sender_email}
            
        records = collection.get(
            where=where_clause,
            limit=limit,
            include=["documents", "metadatas"],
        )
        return _records_to_entries(records)

    def build_context(self, *, sender: str, subject: str, limit: int = 4) -> str:
        self.initialize()

        collection = self._storage._get_client().get_or_create_collection(  # noqa: SLF001
            collection_name=self.collection_name
        )

        entries: list[dict[str, Any]] = []
        seen_keys: set[str] = set()
        sender_email = extract_email_address(sender)
        subject_key = normalize_subject(subject)
        fetch_limit = max(limit, 50)

        if sender_email:
            sender_records = collection.get(
                where={"sender_email": sender_email},
                limit=fetch_limit,
                include=["documents", "metadatas"],
            )
            entries.extend(_records_to_entries(sender_records))

        if subject_key:
            subject_records = collection.get(
                where={"subject_key": subject_key},
                limit=fetch_limit,
                include=["documents", "metadatas"],
            )
            entries.extend(_records_to_entries(subject_records))

        deduped: list[dict[str, Any]] = []
        for entry in entries:
            key = str(entry["metadata"].get("sent_message_id") or entry["id"])
            if key in seen_keys:
                continue
            seen_keys.add(key)
            deduped.append(entry)

        deduped.sort(
            key=lambda entry: str(entry["metadata"].get("created_at", "")),
            reverse=True,
        )
        deduped = deduped[:limit]

        if not deduped:
            return NO_EDIT_LEARNING_CONTEXT

        lines = [
            "Learned edit preferences from how the user revised previous drafts. Apply only if relevant:"
        ]
        for index, entry in enumerate(deduped, start=1):
            metadata = entry["metadata"]
            lines.append(
                "\n".join(
                    [
                        f"Learning {index}",
                        f"Sender: {metadata.get('sender', 'Unknown')}",
                        f"Subject: {metadata.get('subject', 'Unknown')}",
                        str(metadata.get("learning_summary", "")).strip(),
                    ]
                )
            )

        return "\n\n".join(lines)


def _records_to_entries(records: dict[str, Any]) -> list[dict[str, Any]]:
    ids = records.get("ids", [])
    documents = records.get("documents", [])
    metadatas = records.get("metadatas", [])
    entries: list[dict[str, Any]] = []

    for index, doc_id in enumerate(ids):
        entries.append(
            {
                "id": doc_id,
                "document": documents[index] if index < len(documents) else "",
                "metadata": metadatas[index] if index < len(metadatas) else {},
            }
        )

    return entries


class DraftLearningProcessor:
    def __init__(
        self,
        registry: DraftLearningRegistry | None = None,
        learning_store: EditLearningStore | None = None,
    ) -> None:
        self.registry = registry or get_draft_learning_registry()
        self.learning_store = learning_store or get_edit_learning_store()
        self._service = None
        model_name = os.getenv("HERMES_LEARNING_MODEL") or os.getenv("MODEL", "openrouter/google/gemini-2.5-flash")
        
        self._llm = LLM(
            model=model_name,
            base_url="https://openrouter.ai/api/v1",
            api_key=os.getenv("OPENROUTER_API_KEY"),
            stream=False,
            temperature=0.2,
            max_tokens=800,
        )

    def process_pending_drafts(self, limit: int | None = None) -> dict[str, int]:
        pending = self.registry.get_pending_records(limit=limit)
        matched_sent_message_ids = self.registry.get_matched_sent_message_ids()
        summary = {"pending": len(pending), "learned": 0, "unchanged": 0, "unsent": 0}

        if not pending:
            return summary

        for record in pending:
            sent_message = self._find_sent_message_for_record(
                record, matched_sent_message_ids
            )
            if sent_message is None:
                summary["unsent"] += 1
                continue

            sent_message_id, sent_body = sent_message
            matched_sent_message_ids.add(sent_message_id)

            if (
                normalize_body_for_comparison(record.get("draft_body", ""))
                == normalize_body_for_comparison(sent_body)
            ):
                self.registry.mark_processed(
                    draft_id=record["draft_id"],
                    learning_status="sent_without_edits",
                    sent_message_id=sent_message_id,
                )
                summary["unchanged"] += 1
                continue

            learning_summary = self._summarize_edits(
                sender=record.get("sender", ""),
                subject=record.get("subject", ""),
                draft_body=record.get("draft_body", ""),
                sent_body=sent_body,
            )

            self.learning_store.save_learning(
                sender=record.get("sender", ""),
                sender_email=record.get("sender_email", ""),
                subject=record.get("subject", ""),
                subject_key=record.get("subject_key", ""),
                draft_id=record["draft_id"],
                sent_message_id=sent_message_id,
                learning_summary=learning_summary,
            )
            self.registry.mark_processed(
                draft_id=record["draft_id"],
                learning_status="learned",
                sent_message_id=sent_message_id,
                learning_summary=learning_summary,
            )
            summary["learned"] += 1

        return summary

    def _get_service(self):
        if self._service is not None:
            return self._service

        token_path = os.getenv("GMAIL_TOKEN_PATH", "token.json")
        creds = Credentials.from_authorized_user_file(
            token_path,
            [
                "https://www.googleapis.com/auth/gmail.readonly",
                "https://www.googleapis.com/auth/gmail.compose",
            ],
        )
        self._service = build("gmail", "v1", credentials=creds)
        return self._service

    def _find_sent_message_for_record(
        self, record: dict[str, Any], matched_sent_message_ids: set[str]
    ) -> tuple[str, str] | None:
        service = self._get_service()
        thread_id = record.get("thread_id")
        if not thread_id:
            return None

        thread = (
            service.users()
            .threads()
            .get(userId="me", id=thread_id, format="full")
            .execute()
        )

        created_at = _parse_iso_datetime(record.get("draft_created_at", ""))
        candidate_messages: list[dict[str, Any]] = []

        for message in thread.get("messages", []):
            message_id = message.get("id")
            if not message_id or message_id in matched_sent_message_ids:
                continue
            label_ids = set(message.get("labelIds", []))
            if "SENT" not in label_ids:
                continue
            internal_dt = datetime.fromtimestamp(
                int(message.get("internalDate", "0")) / 1000, tz=UTC
            )
            if internal_dt < created_at:
                continue
            candidate_messages.append(message)

        candidate_messages.sort(key=lambda message: int(message.get("internalDate", "0")))

        for message in candidate_messages:
            payload = message.get("payload", {})
            headers = payload.get("headers", [])
            to_header = _get_header_value(headers, "To")
            subject_header = decode_mime_header(_get_header_value(headers, "Subject"))
            if record.get("sender_email") and record["sender_email"] not in to_header.lower():
                continue
            if normalize_subject(subject_header) != record.get("subject_key", ""):
                continue

            body = extract_reply_content(parse_email_body(payload))
            if body:
                return message["id"], body

        return None

    def _summarize_edits(
        self, *, sender: str, subject: str, draft_body: str, sent_body: str
    ) -> str:
        diff_preview = "\n".join(
            unified_diff(
                draft_body.splitlines(),
                sent_body.splitlines(),
                fromfile="draft",
                tofile="sent",
                lineterm="",
            )
        )
        diff_preview = diff_preview[:5000]

        prompt = [
            {
                "role": "system",
                "content": (
                    "You analyze how a user edited an AI-drafted email after review. "
                    "Extract only reusable writing preferences that should improve future drafts. "
                    "Do not mention meetings, availability, or other topic-specific details unless the user edit clearly demonstrates a reusable preference. "
                    "Keep the result concise and practical."
                ),
            },
            {
                "role": "user",
                "content": "\n".join(
                    [
                        f"Recipient: {sender}",
                        f"Subject: {subject}",
                        "",
                        "Original AI draft:",
                        draft_body,
                        "",
                        "Final sent email after user edits:",
                        sent_body,
                        "",
                        "Diff preview:",
                        diff_preview or "(No diff available)",
                        "",
                        "Return short markdown with exactly these headings:",
                        "Observed edits:",
                        "Reusable guidance for same recipient:",
                        "Reusable guidance for same subject:",
                        "Avoid:",
                        "",
                        "Each section should contain short bullet points. If there is no useful lesson for a section, write '- None'.",
                    ]
                ),
            },
        ]

        try:
            result = self._llm.call(prompt)
            return str(result).strip()
        except Exception:
            return "\n".join(
                [
                    "Observed edits:",
                    "- The user changed the original AI draft before sending.",
                    "Reusable guidance for same recipient:",
                    "- Review the final sent wording if a similar tone is needed.",
                    "Reusable guidance for same subject:",
                    "- Reuse only the parts that remain relevant to the new email.",
                    "Avoid:",
                    "- Do not assume the original draft wording was final.",
                ]
            )


def _get_header_value(headers: list[dict[str, Any]], name: str) -> str:
    for header in headers:
        if header.get("name", "").lower() == name.lower():
            return header.get("value", "")
    return ""


def _parse_iso_datetime(value: str) -> datetime:
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(UTC)
    except ValueError:
        return datetime.fromtimestamp(0, tz=UTC)


_draft_learning_registry: DraftLearningRegistry | None = None
_edit_learning_store: EditLearningStore | None = None


def get_draft_learning_registry() -> DraftLearningRegistry:
    global _draft_learning_registry
    if _draft_learning_registry is None:
        _draft_learning_registry = DraftLearningRegistry()
    return _draft_learning_registry


def get_edit_learning_store() -> EditLearningStore:
    global _edit_learning_store
    if _edit_learning_store is None:
        _edit_learning_store = EditLearningStore()
    return _edit_learning_store
