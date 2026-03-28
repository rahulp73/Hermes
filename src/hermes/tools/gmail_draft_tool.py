"""
Gmail Draft Creation Tool for CrewAI

This tool allows the Apollo agent to create draft replies in Gmail.
"""

import base64
import os
from email.mime.text import MIMEText
from typing import Type

from crewai.tools import BaseTool
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from pydantic import BaseModel, Field

from hermes.draft_history import get_draft_history_store


class GmailDraftInput(BaseModel):
    """Input schema for Gmail Draft Tool."""

    draft_body: str = Field(..., description="The email draft text to save in Gmail")
    original_email_id: str = Field(
        ..., description="The ID of the original email to reply to"
    )
    sender: str = Field(..., description="The email address of the original sender")
    subject: str = Field(..., description="The subject of the original email")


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
        """
        Create a draft reply in Gmail

        Args:
            draft_body: The email draft text
            original_email_id: ID of email to reply to
            sender: Original sender email address
            subject: Email subject

        Returns:
            Success or error message
        """
        try:
            token_path = os.getenv("GMAIL_TOKEN_PATH", "token.json")

            if not os.path.exists(token_path):
                return (
                    "Error: Gmail authentication token not found. "
                    "Please run the application first to authenticate."
                )

            creds = Credentials.from_authorized_user_file(
                token_path,
                [
                    "https://www.googleapis.com/auth/gmail.readonly",
                    "https://www.googleapis.com/auth/gmail.compose",
                ],
            )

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

            reply_subject = subject if subject.lower().startswith("re:") else f"Re: {subject}"

            message = MIMEText(draft_body)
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

            try:
                get_draft_history_store().save_draft(
                    sender=sender,
                    subject=subject,
                    draft_body=draft_body,
                    original_email_id=original_email_id,
                    draft_id=draft_id,
                )
            except Exception as vector_error:
                return (
                    f"Successfully created draft in Gmail (Draft ID: {draft_id}), "
                    f"but failed to store draft history in the vector database: {vector_error}"
                )

            return (
                f"Successfully created draft in Gmail (Draft ID: {draft_id}). "
                "The draft is ready for review in your Gmail Drafts folder and has "
                "been stored in draft history."
            )

        except HttpError as error:
            return f"Gmail API error: {error}"
        except Exception as error:
            return f"Error creating draft: {error}"
