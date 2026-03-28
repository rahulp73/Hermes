from __future__ import annotations

import os
import re
from datetime import datetime, UTC
from pathlib import Path
from typing import Any

from crewai.memory.storage.rag_storage import RAGStorage
from crewai.rag.types import SearchResult


PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_VECTOR_DB_PATH = PROJECT_ROOT / "knowledge" / "vector_db"
EMAIL_DRAFT_HISTORY_TYPE = "email_draft_history"
DEFAULT_HISTORY_LIMIT = 3
NO_HISTORY_CONTEXT = "No previous drafted replies were found for this sender."


def get_embedder_config() -> dict[str, Any]:
    return {
        "provider": "ollama",
        "config": {
            "model_name": os.getenv("HERMES_EMBEDDER_MODEL", "nomic-embed-text"),
            "url": os.getenv(
                "HERMES_EMBEDDER_URL", "http://localhost:11434/api/embeddings"
            ),
        },
    }


def extract_email_address(sender: str) -> str:
    match = re.search(r"<([^>]+)>", sender or "")
    if match:
        return match.group(1).strip().lower()
    return (sender or "").strip().lower()


def _looks_like_email_query(value: str) -> bool:
    return "@" in value or ("<" in value and ">" in value)


class DraftHistoryStore:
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
        return f"memory_{EMAIL_DRAFT_HISTORY_TYPE}"

    def initialize(self) -> None:
        if self._storage is not None:
            return

        self.path.mkdir(parents=True, exist_ok=True)
        self._storage = RAGStorage(
            type=EMAIL_DRAFT_HISTORY_TYPE,
            embedder_config=self.embedder_config,
            path=str(self.path),
        )
        self._storage._get_client().get_or_create_collection(  # noqa: SLF001
            collection_name=self.collection_name
        )

    def save_draft(
        self,
        *,
        sender: str,
        subject: str,
        draft_body: str,
        original_email_id: str,
        draft_id: str,
    ) -> None:
        self.initialize()

        sender_email = extract_email_address(sender)
        document = "\n".join(
            [
                f"Sender: {sender}",
                f"Sender Email: {sender_email or 'Unknown'}",
                f"Subject: {subject}",
                "Draft Reply:",
                draft_body,
            ]
        )
        metadata = {
            "sender": sender,
            "sender_email": sender_email,
            "subject": subject,
            "original_email_id": original_email_id,
            "draft_id": draft_id,
            "created_at": datetime.now(UTC).isoformat(timespec="seconds"),
        }
        self._storage.save(document, metadata=metadata)

    def search_previous_drafts(
        self,
        *,
        sender: str,
        subject: str,
        body: str,
        limit: int | None = None,
    ) -> list[SearchResult]:
        self.initialize()

        sender_email = extract_email_address(sender)
        query = "\n".join(
            [
                f"Sender: {sender}",
                f"Subject: {subject}",
                "Incoming email body:",
                body,
            ]
        )
        metadata_filter = {"sender_email": sender_email} if sender_email else None

        return self._storage.search(
            query=query,
            limit=limit or int(os.getenv("HERMES_DRAFT_HISTORY_LIMIT", DEFAULT_HISTORY_LIMIT)),
            filter=metadata_filter,
            score_threshold=float(os.getenv("HERMES_DRAFT_HISTORY_SCORE_THRESHOLD", "0.35")),
        )

    def build_context(
        self,
        *,
        sender: str,
        subject: str,
        body: str,
        limit: int | None = None,
    ) -> str:
        results = self.search_previous_drafts(
            sender=sender,
            subject=subject,
            body=body,
            limit=limit,
        )

        if not results:
            return NO_HISTORY_CONTEXT

        context_blocks = [
            "Previous drafted replies to this sender. Use them only as continuity context and do not copy facts blindly:"
        ]
        for index, result in enumerate(results, start=1):
            metadata = result.get("metadata", {})
            context_blocks.append(
                "\n".join(
                    [
                        f"Match {index} | score={result.get('score', 0):.2f}",
                        f"Created At: {metadata.get('created_at', 'Unknown')}",
                        f"Subject: {metadata.get('subject', 'Unknown')}",
                        f"Draft ID: {metadata.get('draft_id', 'Unknown')}",
                        result.get("content", "").strip(),
                    ]
                )
            )

        return "\n\n".join(context_blocks)

    def list_drafts(
        self,
        *,
        sender: str | None = None,
        limit: int = 10,
    ) -> list[dict[str, Any]]:
        self.initialize()

        collection = self._storage._get_client().get_or_create_collection(  # noqa: SLF001
            collection_name=self.collection_name
        )

        fetch_limit = max(limit, 50) if sender and not _looks_like_email_query(sender) else limit
        query_kwargs: dict[str, Any] = {
            "limit": fetch_limit,
            "include": ["documents", "metadatas"],
        }

        if sender and _looks_like_email_query(sender):
            sender_email = extract_email_address(sender)
            query_kwargs["where"] = {"sender_email": sender_email}

        records = collection.get(**query_kwargs)
        ids = records.get("ids", [])
        documents = records.get("documents", [])
        metadatas = records.get("metadatas", [])

        entries: list[dict[str, Any]] = []
        for index, doc_id in enumerate(ids):
            metadata = metadatas[index] if index < len(metadatas) else {}
            document = documents[index] if index < len(documents) else ""
            entries.append(
                {
                    "id": doc_id,
                    "document": document,
                    "metadata": metadata or {},
                }
            )

        if sender and not _looks_like_email_query(sender):
            sender_lower = sender.lower()
            entries = [
                entry
                for entry in entries
                if sender_lower in str(entry["metadata"].get("sender", "")).lower()
                or sender_lower in str(entry["metadata"].get("sender_email", "")).lower()
            ]

        entries.sort(
            key=lambda entry: str(entry["metadata"].get("created_at", "")),
            reverse=True,
        )
        return entries[:limit]


_draft_history_store: DraftHistoryStore | None = None


def get_draft_history_store() -> DraftHistoryStore:
    global _draft_history_store

    if _draft_history_store is None:
        _draft_history_store = DraftHistoryStore()

    return _draft_history_store
