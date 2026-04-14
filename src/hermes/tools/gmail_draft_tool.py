"""
Gmail Draft Creation Tool for CrewAI
"""

import base64
import logging
import os
from email.mime.text import MIMEText
from typing import Type

from crewai.tools import BaseTool
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from pydantic import BaseModel, Field

from hermes.draft_history import get_draft_history_store
from hermes.draft_learning import get_draft_learning_registry

# Force this logger to always print to console regardless of crew log settings
logger = logging.getLogger(__name__)
_handler = logging.StreamHandler()
_handler.setLevel(logging.DEBUG)
logger.addHandler(_handler)
logger.setLevel(logging.DEBUG)

GMAIL_SCOPES = [
    "https://www.googleapis.com/auth/gmail.readonly",
    "https://www.googleapis.com/auth/gmail.compose",
]


class GmailDraftInput(BaseModel):
    draft_body: str = Field(..., description="The email draft text to save in Gmail")
    original_email_id: str = Field(..., description="The ID of the original email to reply to")
    sender: str = Field(..., description="The email address of the original sender")
    subject: str = Field(..., description="The subject of the original email")


def _load_credentials(token_path: str) -> Credentials:
    if not os.path.exists(token_path):
        raise FileNotFoundError(
            f"Gmail token not found at '{token_path}'. "
            "Run the app once to complete OAuth authentication."
        )
    creds = Credentials.from_authorized_user_file(token_path, GMAIL_SCOPES)
    if creds.expired and creds.refresh_token:
        logger.info("[GmailDraftTool] Token expired — refreshing...")
        creds.refresh(Request())
        with open(token_path, "w") as f:
            f.write(creds.to_json())
        logger.info("[GmailDraftTool] Token refreshed and saved.")
    if not creds.valid:
        raise RuntimeError(
            "Gmail credentials are invalid and could not be refreshed. "
            "Delete token.json and re-authenticate."
        )
    return creds


class GmailDraftTool(BaseTool):
    name: str = "create_gmail_draft"
    description: str = (
        "Creates a draft reply in Gmail. Use this tool when you have generated "
        "an email draft that should be saved in Gmail for the user to review and send. "
        "Do NOT use this tool if the action is 'NO ACTION'."
    )
    args_schema: Type[BaseModel] = GmailDraftInput

    def _run(
        self,
        draft_body: str,
        original_email_id: str,
        sender: str,
        subject: str,
    ) -> str:

        # ── DIAGNOSTIC BLOCK ─────────────────────────────────────────────────
        # This prints EVERY time the tool is actually called by Apollo.
        # If you never see this block in your logs, Apollo is writing
        # "DRAFT CREATED" as plain text without actually invoking the tool.
        print("\n" + "="*60)
        print("[GmailDraftTool] TOOL CALLED — received these values:")
        print(f"  original_email_id : {repr(original_email_id)}")
        print(f"  sender            : {repr(sender)}")
        print(f"  subject           : {repr(subject)}")
        print(f"  draft_body length : {len(draft_body)} chars")
        print(f"  draft_body preview: {repr(draft_body[:120])}")
        print("="*60 + "\n")

        # ── GUARD: Catch un-substituted placeholders ──────────────────────────
        # If CrewAI failed to interpolate inputs, Apollo passes literal strings
        # like "{email_id}" instead of real values. The API throws a 404,
        # it gets caught and returned as an error string, but Apollo still
        # outputs "DRAFT CREATED" because it just sees a non-empty response.
        bad_values = []
        if original_email_id.strip() in ("{email_id}", "", "None", "null"):
            bad_values.append(f"original_email_id is unsubstituted: {repr(original_email_id)}")
        if sender.strip() in ("{sender}", "", "None", "null"):
            bad_values.append(f"sender is unsubstituted: {repr(sender)}")
        if subject.strip() in ("{subject}", "", "None", "null"):
            bad_values.append(f"subject is unsubstituted: {repr(subject)}")
        if not draft_body.strip() or draft_body.strip() in ("<draft text>", "<your drafted email text>"):
            bad_values.append(f"draft_body is empty or a placeholder: {repr(draft_body[:80])}")

        if bad_values:
            error_msg = (
                "TOOL INPUT ERROR — Apollo passed placeholder values instead of real data:\n"
                + "\n".join(f"  - {v}" for v in bad_values)
                + "\nCheck that main.py passes 'email_id' in the inputs dict."
            )
            print(error_msg)
            logger.error(error_msg)
            return f"ERROR: {error_msg}"

        # ── AUTH ──────────────────────────────────────────────────────────────
        token_path = os.getenv("GMAIL_TOKEN_PATH", "token.json")
        try:
            creds = _load_credentials(token_path)
        except (FileNotFoundError, RuntimeError) as auth_err:
            return f"AUTH ERROR: {auth_err}"

        # ── API CALLS ─────────────────────────────────────────────────────────
        try:
            service = build("gmail", "v1", credentials=creds)

            original_message = (
                service.users()
                .messages()
                .get(
                    userId="me",
                    id=original_email_id,
                    format="metadata",
                    metadataHeaders=["Message-ID"],
                )
                .execute()
            )

            thread_id = original_message.get("threadId")

            message_id_header = None
            for header in original_message.get("payload", {}).get("headers", []):
                if header["name"].lower() == "message-id":
                    message_id_header = header["value"]
                    break

            if "<" in sender and ">" in sender:
                to_email = sender.split("<")[1].split(">")[0].strip()
            else:
                to_email = sender.strip()

            reply_subject = (
                subject if subject.lower().startswith("re:") else f"Re: {subject}"
            )

            message = MIMEText(draft_body, "plain", "utf-8")
            message["to"] = to_email
            message["subject"] = reply_subject
            if message_id_header:
                message["In-Reply-To"] = message_id_header
                message["References"] = message_id_header

            raw_message = base64.urlsafe_b64encode(message.as_bytes()).decode("utf-8")

            draft_payload = {
                "message": {
                    "raw": raw_message,
                    "threadId": thread_id,
                }
            }

            draft = (
                service.users()
                .drafts()
                .create(userId="me", body=draft_payload)
                .execute()
            )

            draft_id = draft["id"]
            print(f"[GmailDraftTool] ✓ Draft created successfully. ID: {draft_id}")

        except HttpError as error:
            msg = f"GMAIL API ERROR: {error.status_code} — {error.reason}"
            print(f"[GmailDraftTool] ✗ {msg}")
            return msg
        except Exception as error:
            msg = f"DRAFT CREATION ERROR: {error}"
            print(f"[GmailDraftTool] ✗ {msg}")
            return msg

        # ── VECTOR DB (non-fatal) ─────────────────────────────────────────────
        try:
            get_draft_history_store().save_draft(
                sender=sender,
                subject=subject,
                draft_body=draft_body,
                original_email_id=original_email_id,
                draft_id=draft_id,
            )
        except Exception as vector_error:
            logger.warning(
                "[GmailDraftTool] Draft saved to Gmail (ID: %s) but vector DB failed: %s",
                draft_id, vector_error,
            )

        # ── LEARNING REGISTRY (non-fatal) ────────────────────────────────────
        try:
            if "<" in sender and ">" in sender:
                sender_email = sender.split("<")[1].split(">")[0].strip()
            else:
                sender_email = sender.strip()

            get_draft_learning_registry().register_draft(
                draft_id=draft_id,
                thread_id=thread_id,
                sender=sender,
                sender_email=sender_email,
                subject=subject,
                original_email_id=original_email_id,
                draft_body=draft_body,
            )
            print("[GmailDraftTool] ✓ Draft registered in learning queue successfully.")
        except Exception as learning_error:
            logger.warning(
                "[GmailDraftTool] Draft saved to Gmail (ID: %s) but learning registry failed: %s",
                draft_id, learning_error,
            )

        return f"Successfully created Gmail draft (Draft ID: {draft_id}). Ready for review in Gmail Drafts."